//! Opt-in AT-SPI insertion. Only the focused editable field is read, locally,
//! for change detection. No names, window titles, clipboard or provider context.
use futures_util::StreamExt;
use std::{
    collections::HashMap,
    sync::{
        atomic::{AtomicBool, Ordering},
        mpsc, Arc, Mutex,
    },
    time::Duration,
};
use tokio::sync::mpsc as async_mpsc;
use zbus::{
    proxy::CacheProperties,
    wire::{OwnedObjectPath, OwnedVariant},
    Connection, MatchRule, MessageStream, Proxy,
};
use zeroize::Zeroizing;

type Reference = (String, OwnedObjectPath);
const ACCESSIBLE: &str = "org.a11y.atspi.Accessible";
const TEXT: &str = "org.a11y.atspi.Text";
const MAX_TEXT: usize = 32_000;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Delivery {
    Inserted,
    Unavailable,
    UnsafeField,
    Changed,
    Unconfirmed,
    Cancelled,
}
impl Delivery {
    pub fn message(self) -> &'static str {
        match self {
            Self::Inserted => "Inserted into the focused text field and verified. Result retained here.",
            Self::Unavailable => "Result retained. This application did not expose an accessible input field. Use Copy and paste manually.",
            Self::UnsafeField => "Result retained. Automatic insertion skips password, read-only, selected-text and oversized fields. Use Copy if appropriate.",
            Self::Changed => "Result retained. Focus, text or cursor changed during dictation; nothing was inserted. Use Copy to recover.",
            Self::Unconfirmed => "Result retained. Insertion could not be confirmed. Check the destination before copying to avoid a duplicate.",
            Self::Cancelled => "Insertion cancelled. Result retained.",
        }
    }
}
type Result<T> = std::result::Result<T, Delivery>;
struct Snapshot {
    field: Reference,
    window: Reference,
    text: Zeroizing<String>,
    caret: i32,
}
enum Command {
    Capture(Reference, mpsc::Sender<Result<Snapshot>>),
    Insert(
        Snapshot,
        String,
        Arc<AtomicBool>,
        Arc<AtomicBool>,
        mpsc::Sender<Delivery>,
    ),
    Stop,
}
#[derive(Clone)]
pub struct Integration {
    commands: async_mpsc::UnboundedSender<Command>,
    focused: Arc<Mutex<Option<Reference>>>,
    ready: Arc<AtomicBool>,
}
pub struct Ticket {
    snapshot: mpsc::Receiver<Result<Snapshot>>,
    commands: async_mpsc::UnboundedSender<Command>,
}
impl Ticket {
    /// Run on the existing pipeline worker, never on GTK. Tickets are consumed;
    /// a delayed or ambiguous write is never automatically retried.
    pub fn deliver(self, text: String, cancelled: Arc<AtomicBool>) -> Delivery {
        if cancelled.load(Ordering::Acquire) {
            return Delivery::Cancelled;
        }
        let snapshot = match self.snapshot.recv_timeout(Duration::from_secs(3)) {
            Ok(Ok(snapshot)) => snapshot,
            Ok(Err(reason)) => return reason,
            Err(_) => return Delivery::Unavailable,
        };
        let (send, result) = mpsc::channel();
        let expired = Arc::new(AtomicBool::new(false));
        if self
            .commands
            .send(Command::Insert(
                snapshot,
                text,
                cancelled,
                expired.clone(),
                send,
            ))
            .is_err()
        {
            return Delivery::Unavailable;
        }
        let outcome = result
            .recv_timeout(Duration::from_secs(4))
            .unwrap_or(Delivery::Unconfirmed);
        expired.store(true, Ordering::Release);
        outcome
    }
}
impl Integration {
    pub fn start() -> Self {
        let (commands, receive) = async_mpsc::unbounded_channel();
        let focused = Arc::new(Mutex::new(None));
        let ready = Arc::new(AtomicBool::new(false));
        let integration = Self {
            commands,
            focused: focused.clone(),
            ready: ready.clone(),
        };
        std::thread::spawn(move || {
            if let Ok(runtime) = tokio::runtime::Builder::new_current_thread()
                .enable_all()
                .build()
            {
                let _ = runtime.block_on(run(receive, focused.clone(), ready.clone()));
            }
            ready.store(false, Ordering::Release);
            if let Ok(mut focused) = focused.lock() {
                *focused = None;
            }
        });
        integration
    }
    pub fn ready(&self) -> bool {
        self.ready.load(Ordering::Acquire)
    }
    pub fn prepare(&self) -> Option<Ticket> {
        if !self.ready() {
            return None;
        }
        let reference = self.focused.lock().ok()?.clone()?;
        let (send, snapshot) = mpsc::channel();
        self.commands.send(Command::Capture(reference, send)).ok()?;
        Some(Ticket {
            snapshot,
            commands: self.commands.clone(),
        })
    }
    pub fn stop(&self) {
        self.ready.store(false, Ordering::Release);
        let _ = self.commands.send(Command::Stop);
    }
}
fn has(states: &[u32], bit: usize) -> bool {
    states
        .get(bit / 32)
        .is_some_and(|word| word & (1 << (bit % 32)) != 0)
}
async fn proxy<'a>(
    connection: &'a Connection,
    target: &'a Reference,
    interface: &'a str,
) -> Result<Proxy<'a>> {
    zbus::proxy::Builder::new(connection)
        .destination(target.0.as_str())
        .path(target.1.as_str())
        .interface(interface)
        .cache_properties(CacheProperties::No)
        .build()
        .await
        .map_err(|_| Delivery::Unavailable)
}
async fn states(connection: &Connection, field: &Reference) -> Result<Vec<u32>> {
    proxy(connection, field, ACCESSIBLE)
        .await?
        .call("GetState", &())
        .await
        .map_err(|_| Delivery::Unavailable)
}
async fn safe_field(connection: &Connection, field: &Reference) -> Result<()> {
    let p = proxy(connection, field, ACCESSIBLE).await?;
    let role: u32 = p
        .call("GetRole", &())
        .await
        .map_err(|_| Delivery::Unavailable)?;
    // ATSPI_ROLE_PASSWORD_TEXT = 40. Check before ever reading Text properties.
    if role == 40 {
        return Err(Delivery::UnsafeField);
    }
    let state = states(connection, field).await?;
    // GTK4 exposes SENSITIVE but not ENABLED. Requiring ENABLED would reject
    // working GTK fields. EDITABLE + SENSITIVE + actual focus remain mandatory.
    if has(&state, 6) || has(&state, 43) || ![7, 12, 24, 25, 30].iter().all(|b| has(&state, *b)) {
        return Err(Delivery::Changed);
    }
    let interfaces: Vec<String> = p
        .call("GetInterfaces", &())
        .await
        .map_err(|_| Delivery::Unavailable)?;
    if !interfaces.iter().any(|i| i == TEXT)
        || !interfaces
            .iter()
            .any(|i| i == "org.a11y.atspi.EditableText")
    {
        return Err(Delivery::Unavailable);
    }
    Ok(())
}
async fn active_window(connection: &Connection, field: &Reference) -> Result<Reference> {
    let mut parent = field.clone();
    for _ in 0..32 {
        let p = proxy(connection, &parent, ACCESSIBLE).await?;
        let role: u32 = p
            .call("GetRole", &())
            .await
            .map_err(|_| Delivery::Unavailable)?;
        if [16, 23, 69].contains(&role) {
            return if has(&states(connection, &parent).await?, 1) {
                Ok(parent)
            } else {
                Err(Delivery::Changed)
            };
        }
        parent = p
            .get_property("Parent")
            .await
            .map_err(|_| Delivery::Unavailable)?;
        if parent.0.is_empty() || parent.1.as_str() == "/org/a11y/atspi/null" {
            break;
        }
    }
    Err(Delivery::Unavailable)
}
async fn content(connection: &Connection, field: &Reference) -> Result<(Zeroizing<String>, i32)> {
    let p = proxy(connection, field, TEXT).await?;
    let count: i32 = p
        .get_property("CharacterCount")
        .await
        .map_err(|_| Delivery::Unavailable)?;
    let caret: i32 = p
        .get_property("CaretOffset")
        .await
        .map_err(|_| Delivery::Unavailable)?;
    let selections: i32 = p
        .call("GetNSelections", &())
        .await
        .map_err(|_| Delivery::Unavailable)?;
    if count < 0 || count as usize > MAX_TEXT || caret < 0 || caret > count || selections != 0 {
        return Err(Delivery::UnsafeField);
    }
    let text: String = p
        .call("GetText", &(0i32, count))
        .await
        .map_err(|_| Delivery::Unavailable)?;
    let text = Zeroizing::new(text);
    if text.len() > MAX_TEXT || text.chars().count() != count as usize {
        return Err(Delivery::UnsafeField);
    }
    Ok((text, caret))
}
async fn capture(connection: &Connection, field: Reference) -> Result<Snapshot> {
    let bus = Proxy::new(
        connection,
        "org.freedesktop.DBus",
        "/org/freedesktop/DBus",
        "org.freedesktop.DBus",
    )
    .await
    .map_err(|_| Delivery::Unavailable)?;
    let pid: u32 = bus
        .call("GetConnectionUnixProcessID", &(&field.0,))
        .await
        .map_err(|_| Delivery::Unavailable)?;
    if pid == std::process::id() {
        return Err(Delivery::UnsafeField);
    }
    safe_field(connection, &field).await?;
    let window = active_window(connection, &field).await?;
    let (text, caret) = content(connection, &field).await?;
    Ok(Snapshot {
        field,
        window,
        text,
        caret,
    })
}
async fn insert(
    connection: &Connection,
    snapshot: Snapshot,
    text: String,
    cancelled: &AtomicBool,
    expired: &AtomicBool,
) -> Delivery {
    let before_write = async {
        if cancelled.load(Ordering::Acquire) || expired.load(Ordering::Acquire) {
            return Err(Delivery::Cancelled);
        }
        safe_field(connection, &snapshot.field).await?;
        if active_window(connection, &snapshot.field).await? != snapshot.window {
            return Err(Delivery::Changed);
        }
        let (current, caret) = content(connection, &snapshot.field).await?;
        if current != snapshot.text || caret != snapshot.caret {
            return Err(Delivery::Changed);
        }
        if text.is_empty() || text.len() > MAX_TEXT || text.contains('\0') {
            return Err(Delivery::UnsafeField);
        }
        Ok(())
    };
    match tokio::time::timeout(Duration::from_secs(1), before_write).await {
        Ok(Ok(())) => {}
        Ok(Err(reason)) => return reason,
        Err(_) => return Delivery::Unavailable,
    }
    // Direct object targeting avoids synthetic keystrokes and global clipboard
    // replacement. There is no atomic cross-process compare-and-insert API.
    let write = async {
        let p = proxy(connection, &snapshot.field, "org.a11y.atspi.EditableText").await?;
        if cancelled.load(Ordering::Acquire) || expired.load(Ordering::Acquire) {
            return Err(Delivery::Cancelled);
        }
        let accepted: bool = p
            .call("InsertText", &(snapshot.caret, &text, text.len() as i32))
            .await
            .map_err(|_| Delivery::Unconfirmed)?;
        if !accepted {
            return Err(Delivery::Unconfirmed);
        }
        let byte = snapshot
            .text
            .char_indices()
            .nth(snapshot.caret as usize)
            .map_or(snapshot.text.len(), |(i, _)| i);
        let mut expected = Zeroizing::new(snapshot.text.to_string());
        expected.insert_str(byte, &text);
        let p = proxy(connection, &snapshot.field, TEXT).await?;
        let actual: String = p
            .call("GetText", &(0i32, expected.chars().count() as i32))
            .await
            .map_err(|_| Delivery::Unconfirmed)?;
        let actual = Zeroizing::new(actual);
        let count: i32 = p
            .get_property("CharacterCount")
            .await
            .map_err(|_| Delivery::Unconfirmed)?;
        if actual != expected || count as usize != expected.chars().count() {
            return Err(Delivery::Unconfirmed);
        }
        if safe_field(connection, &snapshot.field).await.is_ok() {
            let _: zbus::Result<bool> = p
                .call(
                    "SetCaretOffset",
                    &(snapshot.caret + text.chars().count() as i32,),
                )
                .await;
        }
        Ok(())
    };
    match tokio::time::timeout(Duration::from_secs(2), write).await {
        Ok(Ok(())) => Delivery::Inserted,
        Ok(Err(Delivery::Cancelled)) => Delivery::Cancelled,
        _ => Delivery::Unconfirmed,
    }
}
async fn run(
    mut commands: async_mpsc::UnboundedReceiver<Command>,
    focused: Arc<Mutex<Option<Reference>>>,
    ready: Arc<AtomicBool>,
) -> Result<()> {
    let connect = async {
        let session = Connection::session()
            .await
            .map_err(|_| Delivery::Unavailable)?;
        let bus = Proxy::new(&session, "org.a11y.Bus", "/org/a11y/bus", "org.a11y.Bus")
            .await
            .map_err(|_| Delivery::Unavailable)?;
        let address: String = bus
            .call("GetAddress", &())
            .await
            .map_err(|_| Delivery::Unavailable)?;
        zbus::connection::Builder::address(address.as_str())
            .build()
            .await
            .map_err(|_| Delivery::Unavailable)
    };
    let connection = tokio::time::timeout(Duration::from_secs(3), connect)
        .await
        .map_err(|_| Delivery::Unavailable)??;
    let setup = async {
        let rule = MatchRule::builder()
            .msg_type(zbus::message::Type::Signal)
            .interface("org.a11y.atspi.Event.Object")
            .member("StateChanged")
            .add_arg("focused")
            .build()
            .map_err(|_| Delivery::Unavailable)?;
        let events = MessageStream::for_match_rule(
            rule,
            &connection,
            Some(std::num::NonZeroUsize::new(64).unwrap()),
        )
        .await
        .map_err(|_| Delivery::Unavailable)?;
        let registry = Proxy::new(
            &connection,
            "org.a11y.atspi.Registry",
            "/org/a11y/atspi/registry",
            "org.a11y.atspi.Registry",
        )
        .await
        .map_err(|_| Delivery::Unavailable)?;
        let _: () = registry
            .call(
                "RegisterEvent",
                &("object:state-changed:focused", Vec::<String>::new(), ""),
            )
            .await
            .map_err(|_| Delivery::Unavailable)?;
        Ok::<_, Delivery>((events, registry))
    };
    let (mut events, registry) = tokio::time::timeout(Duration::from_secs(2), setup)
        .await
        .map_err(|_| Delivery::Unavailable)??;
    ready.store(true, Ordering::Release);
    loop {
        tokio::select! {
            event = events.next() => {
                let Some(Ok(event)) = event else { break; };
                let header = event.header();
                let (Some(sender), Some(path)) = (header.sender(), header.path()) else { continue; };
                let Ok((_, enabled, _, _, _)) = event.body().deserialize::<(String, i32, i32, OwnedVariant, HashMap<String, OwnedVariant>)>() else { continue; };
                let reference = (sender.to_string(), OwnedObjectPath::from(path.to_owned()));
                if let Ok(mut target) = focused.lock() {
                    if enabled == 1 { *target = Some(reference); }
                    else if target.as_ref() == Some(&reference) { *target = None; }
                }
            }
            command = commands.recv() => match command {
                Some(Command::Capture(reference, send)) => {
                    let snapshot = tokio::time::timeout(Duration::from_secs(1), capture(&connection, reference)).await.unwrap_or(Err(Delivery::Unavailable));
                    let _ = send.send(snapshot);
                }
                Some(Command::Insert(snapshot, text, cancelled, expired, send)) => {
                    let outcome = insert(&connection, snapshot, text, &cancelled, &expired).await;
                    let _ = send.send(outcome);
                }
                Some(Command::Stop) | None => break,
            }
        }
    }
    ready.store(false, Ordering::Release);
    let _ = tokio::time::timeout(Duration::from_millis(500), async {
        let _: zbus::Result<()> = registry
            .call("DeregisterEvent", &("object:state-changed:focused", ""))
            .await;
    })
    .await;
    let _ = connection.close().await;
    Ok(())
}

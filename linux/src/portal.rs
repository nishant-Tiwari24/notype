//! GlobalShortcuts with a dedicated D-Bus connection per registration. Dropping an
//! attempt cannot leave another attempt's session or listeners alive.
use crate::shortcuts::Event;
use futures_util::StreamExt;
use std::{collections::HashMap, time::Duration};
use tokio::sync::oneshot;
use zbus::{
    wire::{OwnedObjectPath, OwnedVariant, Variant},
    Connection, Proxy,
};

static SESSION_GATE: tokio::sync::Mutex<()> = tokio::sync::Mutex::const_new(());

const DEST: &str = "org.freedesktop.portal.Desktop";
const PATH: &str = "/org/freedesktop/portal/desktop";
const INTERFACE: &str = "org.freedesktop.portal.GlobalShortcuts";
pub const APP_ID: &str = "so.notype.linux";
type Dict = HashMap<String, OwnedVariant>;
type Shortcut = (String, Dict);

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Bindings {
    pub hold: String,
    pub toggle: String,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Failure {
    Unavailable,
    Identity,
    Session,
    Binding,
    Denied,
    Timeout,
    InvalidBindings,
    InvalidEvent,
    Disconnected,
}
impl Failure {
    pub fn message(self) -> &'static str {
        match self {
            Self::Unavailable => "This desktop does not expose GlobalShortcuts. Use Record, or check your desktop portal installation.",
            Self::Identity => "The desktop could not identify Notype. Install its desktop entry and enable shortcuts again.",
            Self::Session => "The desktop rejected the shortcut session. Check that Notype is installed with its desktop entry, then enable again.",
            Self::Binding => "The desktop could not bind the shortcuts. Check Notype's desktop entry and choose unused combinations, then enable again.",
            Self::Denied => "Shortcut approval was cancelled or denied. You can enable shortcuts again when ready.",
            Self::Timeout => "The desktop did not finish shortcut registration in time. Try enabling shortcuts again.",
            Self::InvalidBindings => "The desktop did not provide two distinct shortcuts. Enable again and choose different bindings.",
            Self::InvalidEvent => "The desktop returned an invalid shortcut event. Recording was cancelled; enable shortcuts again to reconnect.",
            Self::Disconnected => "The desktop shortcut session ended. Recording was cancelled; enable shortcuts again to reconnect.",
        }
    }
}
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Notice {
    Progress(Stage),
    Ready(Bindings),
    Unavailable(Failure),
    Event(Event),
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Stage {
    Identity,
    Session,
    Approval,
}
impl Stage {
    pub fn message(self) -> &'static str {
        match self {
            Self::Identity => "Identifying Notype with the desktop portal…",
            Self::Session => "Creating the desktop shortcut session…",
            Self::Approval => {
                "Waiting for desktop approval. Assign both shortcuts and finish the desktop dialog."
            }
        }
    }
}

#[derive(Clone, Copy)]
pub struct Timeouts {
    pub connect: Duration,
    pub approval: Duration,
    pub close: Duration,
}
impl Default for Timeouts {
    fn default() -> Self {
        Self {
            connect: Duration::from_secs(10),
            approval: Duration::from_secs(120),
            close: Duration::from_secs(2),
        }
    }
}
fn value(s: &str) -> OwnedVariant {
    Variant::from(s).try_to_owned().expect("string is owned")
}
fn bindings(shortcuts: Vec<Shortcut>) -> Result<Bindings, Failure> {
    let mut hold = None;
    let mut toggle = None;
    for (id, info) in shortcuts {
        let description = info
            .get("trigger_description")
            .and_then(|v| <&str>::try_from(v).ok())
            .filter(|s| !s.trim().is_empty() && s.len() <= 256 && !s.chars().any(char::is_control))
            .ok_or(Failure::InvalidBindings)?
            .to_owned();
        match id.as_str() {
            "hold" if hold.is_none() => hold = Some(description),
            "toggle" if toggle.is_none() => toggle = Some(description),
            _ => return Err(Failure::InvalidBindings),
        }
    }
    let result = Bindings {
        hold: hold.ok_or(Failure::InvalidBindings)?,
        toggle: toggle.ok_or(Failure::InvalidBindings)?,
    };
    if result.hold == result.toggle {
        return Err(Failure::InvalidBindings);
    }
    Ok(result)
}
async fn proxy<'a>(
    connection: &'a Connection,
    path: &'a str,
    interface: &'a str,
) -> zbus::Result<Proxy<'a>> {
    Proxy::new(connection, DEST, path, interface).await
}
async fn close_path(connection: &Connection, path: &str, interface: &str, timeout: Duration) {
    let _ = tokio::time::timeout(timeout, async {
        if let Ok(p) = proxy(connection, path, interface).await {
            let _: zbus::Result<()> = p.call("Close", &()).await;
        }
    })
    .await;
}
async fn response(
    stream: &mut zbus::proxy::SignalStream<'_>,
    rejected: Failure,
) -> Result<Dict, Failure> {
    let message = stream.next().await.ok_or(Failure::Disconnected)?;
    let (code, results): (u32, Dict) = message
        .body()
        .deserialize()
        .map_err(|_| Failure::InvalidBindings)?;
    if code == 1 {
        return Err(Failure::Denied);
    }
    if code != 0 {
        return Err(rejected);
    }
    Ok(results)
}

async fn register_host(connection: &Connection) -> Result<(), Failure> {
    // Flatpak gets its identity from the sandbox. Native builds must associate
    // this dedicated connection before any portal request (not GTK's connection).
    if std::path::Path::new("/.flatpak-info").exists() {
        return Ok(());
    }
    match connection
        .call_method(
            Some(DEST),
            PATH,
            Some("org.freedesktop.host.portal.Registry"),
            "Register",
            &(APP_ID, Dict::new()),
        )
        .await
    {
        Ok(_) => Ok(()),
        // Older portals have no registry and derive host identity themselves.
        Err(zbus::Error::FDO(error))
            if matches!(
                *error,
                zbus::fdo::Error::UnknownInterface(_) | zbus::fdo::Error::UnknownMethod(_)
            ) =>
        {
            Ok(())
        }
        Err(_) => Err(Failure::Identity),
    }
}

/// The connection is always closed, including cancellation during CreateSession.
/// Public to permit protocol tests against a private, synthetic portal service.
pub async fn run(
    hold: &str,
    toggle: &str,
    mut cancel: oneshot::Receiver<()>,
    notify: impl Fn(Notice),
    timeouts: Timeouts,
) {
    let _registration = tokio::select! {
        biased;
        _ = &mut cancel => return,
        guard = tokio::time::timeout(timeouts.connect, SESSION_GATE.lock()) => match guard {
            Ok(guard) => guard,
            Err(_) => { notify(Notice::Unavailable(Failure::Timeout)); return; }
        }
    };
    let connection = tokio::select! {
        biased;
        _ = &mut cancel => return,
        result = tokio::time::timeout(timeouts.connect, Connection::session()) => match result {
            Ok(Ok(c)) => c,
            _ => { notify(Notice::Unavailable(Failure::Unavailable)); return; }
        }
    };
    let sender = connection
        .unique_name()
        .expect("session bus assigns a name")
        .as_str()
        .trim_start_matches(':')
        .replace('.', "_");
    let session_path = format!("/org/freedesktop/portal/desktop/session/{sender}/notype");
    let create_path = format!("/org/freedesktop/portal/desktop/request/{sender}/create");
    let bind_path = format!("/org/freedesktop/portal/desktop/request/{sender}/bind");
    let work = async {
        notify(Notice::Progress(Stage::Identity));
        register_host(&connection).await?;
        let p = proxy(&connection, PATH, INTERFACE)
            .await
            .map_err(|_| Failure::Unavailable)?;
        let version: u32 = p
            .get_property("version")
            .await
            .map_err(|_| Failure::Unavailable)?;
        if version < 1 {
            return Err(Failure::Unavailable);
        }
        // Watch the service owner before registration, so an old session can never
        // be accepted as a new one after a portal restart.
        let bus = Proxy::new(
            &connection,
            "org.freedesktop.DBus",
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus",
        )
        .await
        .map_err(|_| Failure::Unavailable)?;
        let owner = bus
            .receive_signal_with_args("NameOwnerChanged", &[(0, DEST)])
            .await
            .map_err(|_| Failure::Unavailable)?;
        let create = proxy(&connection, &create_path, "org.freedesktop.portal.Request")
            .await
            .map_err(|_| Failure::Unavailable)?;
        let mut created = create
            .receive_signal("Response")
            .await
            .map_err(|_| Failure::Unavailable)?;
        let options = Dict::from([
            ("handle_token".into(), value("create")),
            ("session_handle_token".into(), value("notype")),
        ]);
        notify(Notice::Progress(Stage::Session));
        let handle: OwnedObjectPath = p
            .call("CreateSession", &(options,))
            .await
            .map_err(|_| Failure::Session)?;
        if handle.as_str() != create_path {
            return Err(Failure::Unavailable);
        }
        let created = response(&mut created, Failure::Session).await?;
        if created
            .get("session_handle")
            .and_then(|v| <&str>::try_from(v).ok())
            != Some(session_path.as_str())
        {
            return Err(Failure::Unavailable);
        }
        let session = proxy(&connection, &session_path, "org.freedesktop.portal.Session")
            .await
            .map_err(|_| Failure::Unavailable)?;
        let closed = session
            .receive_signal("Closed")
            .await
            .map_err(|_| Failure::Unavailable)?;
        let activated = p
            .receive_signal("Activated")
            .await
            .map_err(|_| Failure::Unavailable)?;
        let deactivated = p
            .receive_signal("Deactivated")
            .await
            .map_err(|_| Failure::Unavailable)?;
        let changed = p
            .receive_signal("ShortcutsChanged")
            .await
            .map_err(|_| Failure::Unavailable)?;
        let bind = proxy(&connection, &bind_path, "org.freedesktop.portal.Request")
            .await
            .map_err(|_| Failure::Unavailable)?;
        let mut bound = bind
            .receive_signal("Response")
            .await
            .map_err(|_| Failure::Unavailable)?;
        let shortcuts = vec![
            (
                "hold",
                Dict::from([
                    ("description".into(), value("Hold to dictate")),
                    ("preferred_trigger".into(), value(hold)),
                ]),
            ),
            (
                "toggle",
                Dict::from([
                    ("description".into(), value("Toggle dictation")),
                    ("preferred_trigger".into(), value(toggle)),
                ]),
            ),
        ];
        let session_object =
            OwnedObjectPath::try_from(session_path.as_str()).map_err(|_| Failure::Unavailable)?;
        notify(Notice::Progress(Stage::Approval));
        let handle: OwnedObjectPath = p
            .call(
                "BindShortcuts",
                &(
                    &session_object,
                    shortcuts,
                    "",
                    Dict::from([("handle_token".into(), value("bind"))]),
                ),
            )
            .await
            .map_err(|_| Failure::Binding)?;
        if handle.as_str() != bind_path {
            return Err(Failure::Unavailable);
        }
        let mut results = response(&mut bound, Failure::Binding).await?;
        let approved: Vec<Shortcut> = results
            .remove("shortcuts")
            .ok_or(Failure::InvalidBindings)?
            .try_into()
            .map_err(|_| Failure::InvalidBindings)?;
        notify(Notice::Ready(bindings(approved)?));
        Ok::<_, Failure>((p, session, closed, activated, deactivated, changed, owner))
    };
    // A deadline covers both CreateSession and BindShortcuts, including all bus
    // calls. Cancellation drops their futures before the best-effort Close calls.
    let registered = tokio::select! {
        biased;
        _ = &mut cancel => None,
        result = tokio::time::timeout(timeouts.approval, work) => Some(result.unwrap_or(Err(Failure::Timeout))),
    };
    let mut failure = None;
    if let Some(result) = registered {
        match result {
            Err(error) => failure = Some(error),
            Ok((
                _p,
                _session,
                mut closed,
                mut activated,
                mut deactivated,
                mut changed,
                mut owner,
            )) => {
                let end = loop {
                    tokio::select! {
                        biased;
                        _ = &mut cancel => break None,
                        _ = connection.closed() => break Some(Failure::Disconnected),
                        _ = closed.next() => break Some(Failure::Disconnected),
                        _ = owner.next() => break Some(Failure::Disconnected),
                        signal = changed.next() => {
                            let Some(signal) = signal else { break Some(Failure::Disconnected); };
                            let Ok((path, shortcuts)) = signal.body().deserialize::<(OwnedObjectPath, Vec<Shortcut>)>() else { break Some(Failure::InvalidBindings); };
                            if path.as_str() != session_path { continue; }
                            match bindings(shortcuts) { Ok(b) => notify(Notice::Ready(b)), Err(e) => break Some(e) }
                        }
                        signal = activated.next() => {
                            let Some(signal) = signal else { break Some(Failure::Disconnected); };
                            let Ok((path, id, _, _)) = signal.body().deserialize::<(OwnedObjectPath, String, u64, Dict)>() else { break Some(Failure::InvalidEvent); };
                            if path.as_str() == session_path { match id.as_str() { "hold" => notify(Notice::Event(Event::HoldDown)), "toggle" => notify(Notice::Event(Event::ToggleDown)), _ => {} } }
                        }
                        signal = deactivated.next() => {
                            let Some(signal) = signal else { break Some(Failure::Disconnected); };
                            let Ok((path, id, _, _)) = signal.body().deserialize::<(OwnedObjectPath, String, u64, Dict)>() else { break Some(Failure::InvalidEvent); };
                            if path.as_str() == session_path { match id.as_str() { "hold" => notify(Notice::Event(Event::HoldUp)), "toggle" => notify(Notice::Event(Event::ToggleUp)), _ => {} } }
                        }
                    }
                };
                failure = end;
            }
        }
    }
    close_path(
        &connection,
        &bind_path,
        "org.freedesktop.portal.Request",
        timeouts.close,
    )
    .await;
    close_path(
        &connection,
        &create_path,
        "org.freedesktop.portal.Request",
        timeouts.close,
    )
    .await;
    close_path(
        &connection,
        &session_path,
        "org.freedesktop.portal.Session",
        timeouts.close,
    )
    .await;
    let _ = tokio::time::timeout(timeouts.close, connection.close()).await;
    if let Some(error) = failure {
        notify(Notice::Unavailable(error));
    }
}
pub fn start(
    hold: String,
    toggle: String,
    notify: impl Fn(Notice) + Send + 'static,
) -> oneshot::Sender<()> {
    let (stop, cancel) = oneshot::channel();
    std::thread::spawn(move || {
        match tokio::runtime::Builder::new_current_thread()
            .enable_all()
            .build()
        {
            Ok(runtime) => {
                runtime.block_on(run(&hold, &toggle, cancel, notify, Timeouts::default()))
            }
            Err(_) => notify(Notice::Unavailable(Failure::Unavailable)),
        }
    });
    stop
}

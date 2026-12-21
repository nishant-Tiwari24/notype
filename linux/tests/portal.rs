#![cfg(feature = "desktop")]
use notype_linux::{
    portal::{self, Bindings, Failure, Notice, Timeouts},
    shortcuts::Event,
};
use std::{
    collections::{HashMap, HashSet},
    sync::{
        atomic::{AtomicUsize, Ordering},
        Arc, Mutex,
    },
    time::Duration,
};
use tokio::sync::{mpsc, oneshot};
use zbus::{
    wire::{OwnedObjectPath, OwnedVariant, Variant},
    Connection,
};
type Dict = HashMap<String, OwnedVariant>;
type Shortcut = (String, Dict);
fn value(s: &str) -> OwnedVariant {
    Variant::from(s).try_to_owned().unwrap()
}
fn approved(duplicate: bool) -> Vec<Shortcut> {
    vec![
        (
            "hold".into(),
            Dict::from([("trigger_description".into(), value("Ctrl+Alt+Space"))]),
        ),
        (
            "toggle".into(),
            Dict::from([(
                "trigger_description".into(),
                value(if duplicate {
                    "Ctrl+Alt+Space"
                } else {
                    "Ctrl+Alt+Shift+Space"
                }),
            )]),
        ),
    ]
}
#[derive(Clone, Copy, PartialEq)]
enum Mode {
    Normal,
    Deny,
    Duplicate,
    StallCreate,
    StallBind,
    NoRegistry,
    DenyRegistry,
}
struct MockPortal {
    mode: Mode,
    path: Arc<Mutex<String>>,
    closes: Arc<AtomicUsize>,
    created: Arc<AtomicUsize>,
    registered: Arc<Mutex<HashSet<String>>>,
}
struct Registry {
    registered: Arc<Mutex<HashSet<String>>>,
    deny: bool,
}
#[zbus::interface(name = "org.freedesktop.host.portal.Registry")]
impl Registry {
    fn register(
        &self,
        app_id: &str,
        options: Dict,
        #[zbus(header)] header: zbus::message::Header<'_>,
    ) -> zbus::fdo::Result<()> {
        assert_eq!(app_id, portal::APP_ID);
        assert!(options.is_empty());
        if self.deny {
            return Err(zbus::fdo::Error::AccessDenied("Synthetic denial".into()));
        }
        assert!(
            self.registered
                .lock()
                .unwrap()
                .insert(header.sender().unwrap().to_string()),
            "Each dedicated connection registers exactly once"
        );
        Ok(())
    }
}
struct Request {
    closes: Arc<AtomicUsize>,
}
#[zbus::interface(name = "org.freedesktop.portal.Request")]
impl Request {
    fn close(&self) {
        self.closes.fetch_add(1, Ordering::SeqCst);
    }
}
struct Session {
    closes: Arc<AtomicUsize>,
}
#[zbus::interface(name = "org.freedesktop.portal.Session")]
impl Session {
    fn close(&self) {
        self.closes.fetch_add(1, Ordering::SeqCst);
    }
}
#[zbus::interface(name = "org.freedesktop.portal.GlobalShortcuts")]
impl MockPortal {
    #[zbus(property, name = "version")]
    fn version(&self) -> u32 {
        1
    }
    async fn create_session(
        &self,
        options: Dict,
        #[zbus(connection)] conn: &Connection,
        #[zbus(header)] header: zbus::message::Header<'_>,
    ) -> zbus::fdo::Result<OwnedObjectPath> {
        if self.mode != Mode::NoRegistry {
            assert!(
                self.registered
                    .lock()
                    .unwrap()
                    .contains(header.sender().unwrap().as_str()),
                "Host identity must be registered on the request connection before CreateSession"
            );
        }
        assert_eq!(
            <&str>::try_from(options.get("handle_token").unwrap()).unwrap(),
            "create"
        );
        let sender = header
            .sender()
            .unwrap()
            .as_str()
            .trim_start_matches(':')
            .replace('.', "_");
        let request = format!("/org/freedesktop/portal/desktop/request/{sender}/create");
        let session = format!("/org/freedesktop/portal/desktop/session/{sender}/notype");
        *self.path.lock().unwrap() = session.clone();
        conn.object_server()
            .at(
                request.as_str(),
                Request {
                    closes: self.closes.clone(),
                },
            )
            .await?;
        conn.object_server()
            .at(
                session.as_str(),
                Session {
                    closes: self.closes.clone(),
                },
            )
            .await?;
        self.created.fetch_add(1, Ordering::SeqCst);
        if self.mode != Mode::StallCreate {
            conn.emit_signal(
                None::<&str>,
                request.as_str(),
                "org.freedesktop.portal.Request",
                "Response",
                &(
                    0u32,
                    Dict::from([("session_handle".into(), value(&session))]),
                ),
            )
            .await?;
        }
        Ok(request.try_into().unwrap())
    }
    async fn bind_shortcuts(
        &self,
        session: OwnedObjectPath,
        shortcuts: Vec<Shortcut>,
        _parent: String,
        _options: Dict,
        #[zbus(connection)] conn: &Connection,
    ) -> zbus::fdo::Result<OwnedObjectPath> {
        assert_eq!(shortcuts.len(), 2);
        assert_eq!(session.as_str(), self.path.lock().unwrap().as_str());
        let request = session
            .as_str()
            .replace("/session/", "/request/")
            .trim_end_matches("notype")
            .to_owned()
            + "bind";
        conn.object_server()
            .at(
                request.as_str(),
                Request {
                    closes: self.closes.clone(),
                },
            )
            .await?;
        if self.mode != Mode::StallBind {
            let results = if self.mode == Mode::Deny {
                Dict::new()
            } else {
                Dict::from([(
                    "shortcuts".into(),
                    Variant::from(approved(self.mode == Mode::Duplicate))
                        .try_to_owned()
                        .unwrap(),
                )])
            };
            conn.emit_signal(
                None::<&str>,
                request.as_str(),
                "org.freedesktop.portal.Request",
                "Response",
                &(if self.mode == Mode::Deny { 1u32 } else { 0u32 }, results),
            )
            .await?;
        }
        Ok(request.try_into().unwrap())
    }
}
struct Harness {
    connection: Connection,
    path: Arc<Mutex<String>>,
    closes: Arc<AtomicUsize>,
    created: Arc<AtomicUsize>,
}
impl Harness {
    async fn new(mode: Mode) -> Self {
        assert_eq!(
            std::env::var("NOTYPE_PORTAL_TEST").as_deref(),
            Ok("1"),
            "Use the isolated test runner"
        );
        let path = Arc::new(Mutex::new(String::new()));
        let closes = Arc::new(AtomicUsize::new(0));
        let created = Arc::new(AtomicUsize::new(0));
        let registered = Arc::new(Mutex::new(HashSet::new()));
        let connection = zbus::connection::Builder::session()
            .name("org.freedesktop.portal.Desktop")
            .serve_at(
                "/org/freedesktop/portal/desktop",
                MockPortal {
                    mode,
                    path: path.clone(),
                    closes: closes.clone(),
                    created: created.clone(),
                    registered: registered.clone(),
                },
            )
            .build()
            .await
            .unwrap();
        if mode != Mode::NoRegistry {
            connection
                .object_server()
                .at(
                    "/org/freedesktop/portal/desktop",
                    Registry {
                        registered,
                        deny: mode == Mode::DenyRegistry,
                    },
                )
                .await
                .unwrap();
        }
        Self {
            connection,
            path,
            closes,
            created,
        }
    }
    fn start(
        &self,
    ) -> (
        oneshot::Sender<()>,
        mpsc::UnboundedReceiver<Notice>,
        tokio::task::JoinHandle<()>,
    ) {
        let (cancel, cancelled) = oneshot::channel();
        let (send, receive) = mpsc::unbounded_channel();
        let task = tokio::spawn(async move {
            portal::run(
                "CTRL+ALT+space",
                "CTRL+ALT+SHIFT+space",
                cancelled,
                move |n| {
                    let _ = send.send(n);
                },
                Timeouts {
                    connect: Duration::from_secs(1),
                    approval: Duration::from_millis(500),
                    close: Duration::from_millis(100),
                },
            )
            .await;
        });
        (cancel, receive, task)
    }
    async fn signal(&self, name: &str, path: Option<&str>, id: &str) {
        let path = OwnedObjectPath::try_from(
            path.map(str::to_owned)
                .unwrap_or_else(|| self.path.lock().unwrap().clone()),
        )
        .unwrap();
        self.connection
            .emit_signal(
                None::<&str>,
                "/org/freedesktop/portal/desktop",
                "org.freedesktop.portal.GlobalShortcuts",
                name,
                &(path, id, 10u64, Dict::new()),
            )
            .await
            .unwrap();
    }
}
async fn next(rx: &mut mpsc::UnboundedReceiver<Notice>) -> Notice {
    tokio::time::timeout(Duration::from_secs(2), async {
        loop {
            let notice = rx.recv().await.unwrap();
            if !matches!(notice, Notice::Progress(_)) {
                return notice;
            }
        }
    })
    .await
    .unwrap()
}
fn execute(future: impl std::future::Future<Output = ()>) {
    tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
        .unwrap()
        .block_on(future);
}

#[test]
#[ignore = "Requires private D-Bus: python3 tests/run_portal.py"]
fn approval_signals_changed_bindings_and_cleanup() {
    execute(async {
        let h = Harness::new(Mode::Normal).await;
        let (cancel, mut rx, task) = h.start();
        assert_eq!(
            next(&mut rx).await,
            Notice::Ready(Bindings {
                hold: "Ctrl+Alt+Space".into(),
                toggle: "Ctrl+Alt+Shift+Space".into()
            })
        );
        h.signal("Activated", Some("/unrelated/session"), "hold")
            .await;
        h.signal("Activated", None, "unknown").await;
        h.signal("Activated", None, "hold").await;
        assert_eq!(next(&mut rx).await, Notice::Event(Event::HoldDown));
        h.signal("Deactivated", None, "hold").await;
        assert_eq!(next(&mut rx).await, Notice::Event(Event::HoldUp));
        h.signal("Activated", None, "toggle").await;
        assert_eq!(next(&mut rx).await, Notice::Event(Event::ToggleDown));
        let path = OwnedObjectPath::try_from(h.path.lock().unwrap().clone()).unwrap();
        let mut changed = approved(false);
        changed[0]
            .1
            .insert("trigger_description".into(), value("Super+F8"));
        h.connection
            .emit_signal(
                None::<&str>,
                "/org/freedesktop/portal/desktop",
                "org.freedesktop.portal.GlobalShortcuts",
                "ShortcutsChanged",
                &(path, changed),
            )
            .await
            .unwrap();
        assert!(matches!(next(&mut rx).await, Notice::Ready(b) if b.hold=="Super+F8"));
        cancel.send(()).unwrap();
        task.await.unwrap();
        assert_eq!(h.closes.load(Ordering::SeqCst), 3);
    });
}
#[test]
#[ignore = "Requires private D-Bus: python3 tests/run_portal.py"]
fn denial_and_conflicting_bindings_are_recoverable() {
    execute(async {
        for (mode, failure) in [
            (Mode::Deny, Failure::Denied),
            (Mode::Duplicate, Failure::InvalidBindings),
        ] {
            let h = Harness::new(mode).await;
            let (_cancel, mut rx, task) = h.start();
            assert_eq!(next(&mut rx).await, Notice::Unavailable(failure));
            task.await.unwrap();
            assert_eq!(h.closes.load(Ordering::SeqCst), 3);
            h.connection.close().await.unwrap();
        }
    });
}
#[test]
#[ignore = "Requires private D-Bus: python3 tests/run_portal.py"]
fn cancellation_cleans_pending_create_and_bind() {
    execute(async {
        for mode in [Mode::StallCreate, Mode::StallBind] {
            let h = Harness::new(mode).await;
            let (cancel, mut rx, task) = h.start();
            let deadline = std::time::Instant::now() + Duration::from_secs(2);
            while h.created.load(Ordering::SeqCst) == 0 {
                assert!(
                    std::time::Instant::now() < deadline,
                    "CreateSession was not reached"
                );
                tokio::time::sleep(Duration::from_millis(5)).await;
            }
            tokio::time::sleep(Duration::from_millis(50)).await;
            cancel.send(()).unwrap();
            tokio::time::timeout(Duration::from_secs(1), task)
                .await
                .unwrap()
                .unwrap();
            while let Ok(notice) = rx.try_recv() {
                assert!(matches!(notice, Notice::Progress(_)));
            }
            assert!(h.closes.load(Ordering::SeqCst) >= 2);
            h.connection.close().await.unwrap();
        }
    });
}
#[test]
#[ignore = "Requires private D-Bus: python3 tests/run_portal.py"]
fn timeout_closes_pending_session() {
    execute(async {
        let h = Harness::new(Mode::StallCreate).await;
        let (_cancel, mut rx, task) = h.start();
        assert_eq!(next(&mut rx).await, Notice::Unavailable(Failure::Timeout));
        task.await.unwrap();
        assert!(h.closes.load(Ordering::SeqCst) >= 2);
    });
}
#[test]
#[ignore = "Requires private D-Bus: python3 tests/run_portal.py"]
fn portal_restart_invalidates_old_session() {
    execute(async {
        let h = Harness::new(Mode::Normal).await;
        let (_cancel, mut rx, task) = h.start();
        assert!(matches!(next(&mut rx).await, Notice::Ready(_)));
        h.connection.close().await.unwrap();
        assert_eq!(
            next(&mut rx).await,
            Notice::Unavailable(Failure::Disconnected)
        );
        tokio::time::timeout(Duration::from_secs(2), task)
            .await
            .unwrap()
            .unwrap();
    });
}
#[test]
#[ignore = "Requires private D-Bus: python3 tests/run_portal.py"]
fn compositor_session_closed_is_reported() {
    execute(async {
        let h = Harness::new(Mode::Normal).await;
        let (_cancel, mut rx, task) = h.start();
        assert!(matches!(next(&mut rx).await, Notice::Ready(_)));
        let path = h.path.lock().unwrap().clone();
        h.connection
            .emit_signal(
                None::<&str>,
                path.as_str(),
                "org.freedesktop.portal.Session",
                "Closed",
                &(Dict::new(),),
            )
            .await
            .unwrap();
        assert_eq!(
            next(&mut rx).await,
            Notice::Unavailable(Failure::Disconnected)
        );
        task.await.unwrap();
    });
}

#[test]
#[ignore = "Requires private D-Bus: python3 tests/run_portal.py"]
fn rapid_reenable_waits_for_previous_session_cleanup() {
    execute(async {
        let h = Harness::new(Mode::Normal).await;
        let (first, mut rx, task) = h.start();
        assert!(matches!(next(&mut rx).await, Notice::Ready(_)));
        first.send(()).unwrap();
        let (second, mut rx2, task2) = h.start();
        assert!(matches!(next(&mut rx2).await, Notice::Ready(_)));
        assert_eq!(h.closes.load(Ordering::SeqCst), 3);
        second.send(()).unwrap();
        task.await.unwrap();
        task2.await.unwrap();
        assert_eq!(h.closes.load(Ordering::SeqCst), 6);
    });
}

#[test]
#[ignore = "Requires private D-Bus: python3 tests/run_portal.py"]
fn legacy_portal_without_host_registry_still_registers_shortcuts() {
    execute(async {
        let h = Harness::new(Mode::NoRegistry).await;
        let (cancel, mut rx, task) = h.start();
        assert!(matches!(next(&mut rx).await, Notice::Ready(_)));
        cancel.send(()).unwrap();
        task.await.unwrap();
        assert_eq!(h.closes.load(Ordering::SeqCst), 3);
    });
}

#[test]
#[ignore = "Requires private D-Bus: python3 tests/run_portal.py"]
fn rejected_host_identity_stops_before_session_creation() {
    execute(async {
        let h = Harness::new(Mode::DenyRegistry).await;
        let (_cancel, mut rx, task) = h.start();
        assert_eq!(next(&mut rx).await, Notice::Unavailable(Failure::Identity));
        task.await.unwrap();
        assert_eq!(h.created.load(Ordering::SeqCst), 0);
    });
}

#[test]
#[ignore = "Requires private D-Bus: python3 tests/run_portal.py"]
fn malformed_release_event_fails_closed_instead_of_leaving_capture_active() {
    execute(async {
        let h = Harness::new(Mode::Normal).await;
        let (_cancel, mut rx, task) = h.start();
        assert!(matches!(next(&mut rx).await, Notice::Ready(_)));
        h.signal("Activated", None, "hold").await;
        assert_eq!(next(&mut rx).await, Notice::Event(Event::HoldDown));
        let path = OwnedObjectPath::try_from(h.path.lock().unwrap().clone()).unwrap();
        h.connection
            .emit_signal(
                None::<&str>,
                "/org/freedesktop/portal/desktop",
                "org.freedesktop.portal.GlobalShortcuts",
                "Deactivated",
                &(path, "hold", 10u64),
            )
            .await
            .unwrap();
        assert_eq!(
            next(&mut rx).await,
            Notice::Unavailable(Failure::InvalidEvent)
        );
        task.await.unwrap();
        assert_eq!(h.closes.load(Ordering::SeqCst), 3);
    });
}

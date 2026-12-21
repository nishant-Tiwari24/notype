#![cfg(feature = "desktop")]
//! Synthetic AT-SPI server in a separate process on a private, non-activating bus.
use notype_linux::insertion::{Delivery, Integration};
use std::{
    collections::HashMap,
    process::{Command, Stdio},
    sync::{
        atomic::{AtomicBool, Ordering},
        Arc, Mutex,
    },
    time::Duration,
};
use zbus::{
    wire::{OwnedObjectPath, OwnedVariant},
    Connection, Proxy,
};
type Ref = (String, OwnedObjectPath);
const FIELD: &str = "/synthetic/field";
const WINDOW: &str = "/synthetic/window";
const SERVICE: &str = "so.notype.SyntheticField";
fn path(p: &str) -> OwnedObjectPath {
    p.try_into().unwrap()
}
struct Data {
    text: String,
    caret: i32,
    mode: u32,
    writes: u32,
    reads: u32,
    registered: bool,
}
impl Default for Data {
    fn default() -> Self {
        Self {
            text: "αβ suffix".into(),
            caret: 2,
            mode: 0,
            writes: 0,
            reads: 0,
            registered: false,
        }
    }
}
type Shared = Arc<Mutex<Data>>;
struct Bus;
#[zbus::interface(name = "org.a11y.Bus")]
impl Bus {
    fn get_address(&self) -> String {
        std::env::var("DBUS_SESSION_BUS_ADDRESS").unwrap()
    }
}
struct Registry(Shared);
#[zbus::interface(name = "org.a11y.atspi.Registry")]
impl Registry {
    fn register_event(&self, event: &str, properties: Vec<String>, app: &str) {
        assert_eq!(event, "object:state-changed:focused");
        assert!(properties.is_empty());
        assert!(app.is_empty());
        self.0.lock().unwrap().registered = true;
    }
    fn deregister_event(&self, event: &str, app: &str) {
        assert_eq!(event, "object:state-changed:focused");
        assert!(app.is_empty());
        self.0.lock().unwrap().registered = false;
    }
}
struct Accessible(Shared, bool);
#[zbus::interface(name = "org.a11y.atspi.Accessible")]
impl Accessible {
    fn get_role(&self) -> u32 {
        if self.1 {
            23
        } else if self.0.lock().unwrap().mode == 1 {
            40
        } else {
            79
        }
    }
    fn get_state(&self) -> Vec<u32> {
        let mode = self.0.lock().unwrap().mode;
        let bits: &[u32] = if self.1 {
            if mode == 7 {
                &[]
            } else {
                &[1]
            }
        } else if mode == 2 {
            &[8, 12, 24, 25, 30]
        } else if mode == 11 {
            &[7, 12, 24, 25, 30]
        } else if mode == 6 {
            &[7, 8, 24, 25, 30]
        } else {
            &[7, 8, 12, 24, 25, 30]
        };
        vec![bits.iter().fold(0, |state, b| state | (1 << b)), 0]
    }
    fn get_interfaces(&self) -> Vec<String> {
        vec![
            "org.a11y.atspi.Text".into(),
            "org.a11y.atspi.EditableText".into(),
        ]
    }
    #[zbus(property)]
    fn parent(&self) -> Ref {
        (
            SERVICE.into(),
            path(if self.1 {
                "/org/a11y/atspi/null"
            } else {
                WINDOW
            }),
        )
    }
}
struct Text(Shared);
#[zbus::interface(name = "org.a11y.atspi.Text")]
impl Text {
    #[zbus(property)]
    fn character_count(&self) -> i32 {
        self.0.lock().unwrap().text.chars().count() as i32
    }
    #[zbus(property)]
    fn caret_offset(&self) -> i32 {
        self.0.lock().unwrap().caret
    }
    fn get_n_selections(&self) -> i32 {
        i32::from(self.0.lock().unwrap().mode == 3)
    }
    fn get_text(&self, start: i32, end: i32) -> String {
        let mut d = self.0.lock().unwrap();
        d.reads += 1;
        assert!(start >= 0 && end >= start);
        d.text
            .chars()
            .skip(start as usize)
            .take((end - start) as usize)
            .collect()
    }
    fn set_caret_offset(&self, caret: i32) -> bool {
        self.0.lock().unwrap().caret = caret;
        true
    }
}
struct Editable(Shared);
#[zbus::interface(name = "org.a11y.atspi.EditableText")]
impl Editable {
    async fn insert_text(&self, position: i32, text: &str, length: i32) -> bool {
        assert_eq!(
            length,
            text.len() as i32,
            "AT-SPI length is bytes, position is characters"
        );
        let mode = self.0.lock().unwrap().mode;
        if mode == 10 {
            tokio::time::sleep(Duration::from_secs(3)).await;
        }
        let mut d = self.0.lock().unwrap();
        d.writes += 1;
        if mode == 8 {
            return false;
        }
        let byte = d
            .text
            .char_indices()
            .nth(position as usize)
            .map_or(d.text.len(), |(i, _)| i);
        d.text
            .insert_str(byte, if mode == 9 { "changed" } else { text });
        true
    }
}
struct Control(Shared, Arc<AtomicBool>);
#[zbus::interface(name = "so.notype.SyntheticControl")]
impl Control {
    fn reset(&self, mode: u32) {
        *self.0.lock().unwrap() = Data {
            mode,
            registered: true,
            ..Data::default()
        };
    }
    fn mutate(&self, mode: u32) {
        let mut d = self.0.lock().unwrap();
        match mode {
            4 => d.text = "Synthetic changed content".into(),
            5 => d.caret = 0,
            _ => d.mode = mode,
        }
    }
    fn stats(&self) -> (u32, u32, String, i32, bool) {
        let d = self.0.lock().unwrap();
        (d.writes, d.reads, d.text.clone(), d.caret, d.registered)
    }
    async fn focus(&self, #[zbus(connection)] c: &Connection) {
        let zero: OwnedVariant = 0i32.into();
        c.emit_signal(
            None::<&str>,
            FIELD,
            "org.a11y.atspi.Event.Object",
            "StateChanged",
            &(
                "focused",
                1i32,
                0i32,
                zero,
                HashMap::<String, OwnedVariant>::new(),
            ),
        )
        .await
        .unwrap();
    }
    fn shutdown(&self) {
        self.1.store(true, Ordering::Release);
    }
}
#[test]
#[ignore = "Private bus fixture, launched by integration test"]
fn fixture() {
    if std::env::var("NOTYPE_ATSPI_FIXTURE").as_deref() != Ok("1") {
        return;
    }
    assert_eq!(std::env::var("NOTYPE_DESKTOP_TEST").as_deref(), Ok("1"));
    tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
        .unwrap()
        .block_on(async {
            let data = Arc::new(Mutex::new(Data::default()));
            let quit = Arc::new(AtomicBool::new(false));
            let _connection = zbus::connection::Builder::session()
                .name(SERVICE)
                .name("org.a11y.Bus")
                .name("org.a11y.atspi.Registry")
                .serve_at("/org/a11y/bus", Bus)
                .serve_at("/org/a11y/atspi/registry", Registry(data.clone()))
                .serve_at(FIELD, Accessible(data.clone(), false))
                .serve_at(FIELD, Text(data.clone()))
                .serve_at(FIELD, Editable(data.clone()))
                .serve_at(WINDOW, Accessible(data.clone(), true))
                .serve_at("/Control", Control(data, quit.clone()))
                .build()
                .await
                .unwrap();
            while !quit.load(Ordering::Acquire) {
                tokio::time::sleep(Duration::from_millis(20)).await;
            }
        });
}
struct Child(std::process::Child);
impl Drop for Child {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}
#[test]
#[ignore = "Run with tests/run_desktop.py on a private bus"]
fn guarded_cross_process_insertion() {
    assert_eq!(std::env::var("NOTYPE_DESKTOP_TEST").as_deref(), Ok("1"));
    let _child = Child(
        Command::new(std::env::current_exe().unwrap())
            .args(["--ignored", "--exact", "fixture", "--nocapture"])
            .env("NOTYPE_ATSPI_FIXTURE", "1")
            .stdout(Stdio::null())
            .spawn()
            .unwrap(),
    );
    tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
        .unwrap()
        .block_on(async {
            let connection = Connection::session().await.unwrap();
            let control = Proxy::new(
                &connection,
                SERVICE,
                "/Control",
                "so.notype.SyntheticControl",
            )
            .await
            .unwrap();
            let ready = async {
                loop {
                    if control
                        .call::<_, _, (u32, u32, String, i32, bool)>("Stats", &())
                        .await
                        .is_ok()
                    {
                        break;
                    }
                    tokio::time::sleep(Duration::from_millis(20)).await;
                }
            };
            tokio::time::timeout(Duration::from_secs(5), ready)
                .await
                .unwrap();
            let integration = Integration::start();
            tokio::time::timeout(Duration::from_secs(5), async {
                while !integration.ready() {
                    tokio::time::sleep(Duration::from_millis(10)).await;
                }
            })
            .await
            .unwrap();
            for (initial, mutation, expected) in [
                (0u32, 0u32, Delivery::Inserted),
                (11, 0, Delivery::Inserted),
                (1, 0, Delivery::UnsafeField),
                (2, 0, Delivery::Changed),
                (3, 0, Delivery::UnsafeField),
                (0, 4, Delivery::Changed),
                (0, 5, Delivery::Changed),
                (0, 6, Delivery::Changed),
                (0, 7, Delivery::Changed),
                (0, 8, Delivery::Unconfirmed),
                (0, 9, Delivery::Unconfirmed),
                (0, 10, Delivery::Unconfirmed),
            ] {
                let _: () = control.call("Reset", &(initial,)).await.unwrap();
                let _: () = control.call("Focus", &()).await.unwrap();
                tokio::time::sleep(Duration::from_millis(50)).await;
                let ticket = integration
                    .prepare()
                    .expect("Focus event must identify fixture field");
                tokio::time::sleep(Duration::from_millis(100)).await;
                if mutation != 0 {
                    let _: () = control.call("Mutate", &(mutation,)).await.unwrap();
                }
                let delivery = tokio::task::spawn_blocking(move || {
                    ticket.deliver(" café 🦀".into(), Arc::new(AtomicBool::new(false)))
                })
                .await
                .unwrap();
                assert_eq!(delivery, expected, "scenario {initial}/{mutation}");
                if mutation == 10 {
                    tokio::time::sleep(Duration::from_millis(1200)).await;
                }
                let (writes, reads, text, caret, _): (u32, u32, String, i32, bool) =
                    control.call("Stats", &()).await.unwrap();
                assert_eq!(
                    writes,
                    u32::from(expected == Delivery::Inserted || expected == Delivery::Unconfirmed),
                    "No automatic retry"
                );
                if initial == 1 {
                    assert_eq!(reads, 0, "Never read password text");
                }
                if expected == Delivery::Inserted {
                    assert_eq!(text, "αβ café 🦀 suffix");
                    assert_eq!(caret, 9);
                }
            }
            let _: () = control.call("Reset", &(0u32,)).await.unwrap();
            let _: () = control.call("Focus", &()).await.unwrap();
            tokio::time::sleep(Duration::from_millis(50)).await;
            let ticket = integration.prepare().unwrap();
            assert_eq!(
                tokio::task::spawn_blocking(
                    move || ticket.deliver("Synthetic".into(), Arc::new(AtomicBool::new(true)))
                )
                .await
                .unwrap(),
                Delivery::Cancelled
            );
            let (writes, _, _, _, _): (u32, u32, String, i32, bool) =
                control.call("Stats", &()).await.unwrap();
            assert_eq!(writes, 0);
            integration.stop();
            assert!(integration.prepare().is_none());
            tokio::time::timeout(Duration::from_secs(2), async {
                loop {
                    let (_, _, _, _, registered): (u32, u32, String, i32, bool) =
                        control.call("Stats", &()).await.unwrap();
                    if !registered {
                        break;
                    }
                    tokio::time::sleep(Duration::from_millis(20)).await;
                }
            })
            .await
            .unwrap();
            let _: () = control.call("Shutdown", &()).await.unwrap();
        });
}

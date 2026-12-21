#![cfg(feature = "desktop")]
use notype_linux::tray::{self, Action};
use std::{
    collections::HashMap,
    sync::{Arc, Mutex},
    time::Duration,
};
use zbus::{
    wire::{OwnedObjectPath, OwnedVariant},
    Proxy,
};
struct Watcher(Arc<Mutex<Option<String>>>);
type LayoutReply = (u32, (i32, HashMap<String, OwnedVariant>, Vec<OwnedVariant>));
#[zbus::interface(name = "org.kde.StatusNotifierWatcher")]
impl Watcher {
    fn register_status_notifier_item(
        &self,
        service: &str,
        #[zbus(header)] header: zbus::message::Header<'_>,
    ) {
        assert_eq!(service, "/StatusNotifierItem");
        *self.0.lock().unwrap() = Some(header.sender().unwrap().to_string());
    }
}
#[test]
#[ignore = "Run with tests/run_desktop.py"]
fn tray_registration_menu_actions_and_cleanup() {
    assert_eq!(std::env::var("NOTYPE_DESKTOP_TEST").as_deref(), Ok("1"));
    tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
        .unwrap()
        .block_on(async {
            let service = Arc::new(Mutex::new(None));
            let connection = zbus::connection::Builder::session()
                .name("org.kde.StatusNotifierWatcher")
                .serve_at("/StatusNotifierWatcher", Watcher(service.clone()))
                .build()
                .await
                .unwrap();
            let (send, mut actions) = tokio::sync::mpsc::unbounded_channel();
            let (ready, mut availability) = tokio::sync::mpsc::unbounded_channel();
            let stop = tray::start(
                move |action| {
                    send.send(action).unwrap();
                },
                move |available| {
                    ready.send(available).unwrap();
                },
            );
            assert_eq!(
                tokio::time::timeout(Duration::from_secs(5), availability.recv())
                    .await
                    .unwrap(),
                Some(true)
            );
            let service = service.lock().unwrap().clone().unwrap();
            let item = Proxy::new(
                &connection,
                service.as_str(),
                "/StatusNotifierItem",
                "org.kde.StatusNotifierItem",
            )
            .await
            .unwrap();
            let path: OwnedObjectPath = item.get_property("Menu").await.unwrap();
            assert_eq!(path.as_str(), "/Menu");
            let _: () = item.call("Activate", &(0i32, 0i32)).await.unwrap();
            assert_eq!(actions.recv().await, Some(Action::Open));
            let menu = Proxy::new(
                &connection,
                service.as_str(),
                "/Menu",
                "com.canonical.dbusmenu",
            )
            .await
            .unwrap();
            let (revision, (id, _, children)): LayoutReply = menu
                .call("GetLayout", &(0i32, -1i32, Vec::<String>::new()))
                .await
                .unwrap();
            assert_eq!((revision, id, children.len()), (1, 0, 4));
            for (id, expected) in [
                (1, Action::Open),
                (2, Action::Toggle),
                (3, Action::Cancel),
                (4, Action::Quit),
            ] {
                let _: () = menu
                    .call("Event", &(id, "clicked", OwnedVariant::from(0i32), 0u32))
                    .await
                    .unwrap();
                assert_eq!(actions.recv().await, Some(expected));
            }
            assert!(menu
                .call::<_, _, ()>("Event", &(99i32, "clicked", OwnedVariant::from(0i32), 0u32))
                .await
                .is_err());
            assert!(actions.try_recv().is_err());
            stop.send(()).unwrap();
            let bus = Proxy::new(
                &connection,
                "org.freedesktop.DBus",
                "/org/freedesktop/DBus",
                "org.freedesktop.DBus",
            )
            .await
            .unwrap();
            tokio::time::timeout(Duration::from_secs(2), async {
                loop {
                    let owned: bool = bus.call("NameHasOwner", &(&service,)).await.unwrap();
                    if !owned {
                        break;
                    }
                    tokio::time::sleep(Duration::from_millis(20)).await;
                }
            })
            .await
            .unwrap();
            let _ = connection.close().await;
            let (send, mut receive) = tokio::sync::mpsc::unbounded_channel();
            let _stop = tray::start(
                |_| {},
                move |ready| {
                    let _ = send.send(ready);
                },
            );
            assert_eq!(
                tokio::time::timeout(Duration::from_secs(5), receive.recv())
                    .await
                    .unwrap(),
                Some(false)
            );
        });
}

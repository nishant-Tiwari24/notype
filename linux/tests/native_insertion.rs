#![cfg(feature = "desktop")]
//! Private Weston/Xvfb + real AT-SPI + a separate GTK process. No microphone/API.
use gtk::{glib, prelude::*};
use notype_linux::insertion::{Delivery, Integration};
use std::{
    process::{Command, Stdio},
    sync::{
        atomic::{AtomicBool, Ordering},
        Arc, Mutex,
    },
    time::Duration,
};
use zbus::{Connection, Proxy};
const SERVICE: &str = "so.notype.NativeFixture";
struct Control {
    focus: Arc<AtomicBool>,
    text: Arc<Mutex<String>>,
    focused: Arc<AtomicBool>,
    active: Arc<AtomicBool>,
}
#[zbus::interface(name = "so.notype.NativeControl")]
impl Control {
    fn focus(&self) {
        self.focus.store(true, Ordering::Release);
    }
    fn text(&self) -> String {
        self.text.lock().unwrap().clone()
    }
    fn state(&self) -> (bool, bool) {
        (
            self.focused.load(Ordering::Acquire),
            self.active.load(Ordering::Acquire),
        )
    }
}
struct Child(std::process::Child);
impl Drop for Child {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}
#[test]
#[ignore = "Private GTK fixture only"]
fn gtk_fixture() {
    if std::env::var("NOTYPE_NATIVE_FIXTURE").as_deref() != Ok("1") {
        return;
    }
    assert_eq!(std::env::var("NOTYPE_UI_TEST").as_deref(), Ok("1"));
    gtk::init().unwrap();
    let window = gtk::Window::builder()
        .title("Synthetic Notype insertion target")
        .default_width(400)
        .default_height(200)
        .build();
    let contents = gtk::Box::new(gtk::Orientation::Vertical, 6);
    let button = gtk::Button::with_label("Synthetic focus target");
    contents.append(&button);
    let view = gtk::TextView::new();
    view.set_vexpand(true);
    view.buffer().set_text("αβ");
    contents.append(&view);
    window.set_child(Some(&contents));
    window.present();
    button.grab_focus();
    let focus = Arc::new(AtomicBool::new(false));
    let text = Arc::new(Mutex::new(String::new()));
    let focused = Arc::new(AtomicBool::new(false));
    let active = Arc::new(AtomicBool::new(false));
    let (stop, stopped) = tokio::sync::oneshot::channel::<()>();
    std::thread::spawn({
        let focus = focus.clone();
        let text = text.clone();
        let focused = focused.clone();
        let active = active.clone();
        move || {
            tokio::runtime::Builder::new_current_thread()
                .enable_all()
                .build()
                .unwrap()
                .block_on(async {
                    let _connection = zbus::connection::Builder::session()
                        .name(SERVICE)
                        .serve_at(
                            "/Control",
                            Control {
                                focus,
                                text,
                                focused,
                                active,
                            },
                        )
                        .build()
                        .await
                        .unwrap();
                    let _ = stopped.await;
                });
        }
    });
    let weak_window = window.downgrade();
    glib::timeout_add_local(Duration::from_millis(20), move || {
        if focus.swap(false, Ordering::AcqRel) {
            view.grab_focus();
            view.buffer().place_cursor(&view.buffer().end_iter());
        }
        let b = view.buffer();
        *text.lock().unwrap() = b.text(&b.start_iter(), &b.end_iter(), false).to_string();
        focused.store(view.has_focus(), Ordering::Release);
        active.store(
            weak_window.upgrade().is_some_and(|w| w.is_active()),
            Ordering::Release,
        );
        glib::ControlFlow::Continue
    });
    let main = glib::MainLoop::new(None, false);
    window.connect_close_request({
        let main = main.clone();
        move |_| {
            main.quit();
            glib::Propagation::Proceed
        }
    });
    glib::timeout_add_local_once(Duration::from_secs(30), {
        let main = main.clone();
        move || main.quit()
    });
    main.run();
    let _ = stop.send(());
}
#[test]
#[ignore = "Run tests/run_ui.py --native-insertion with a private compositor and bus"]
fn real_gtk_accessibility_insertion() {
    assert_eq!(std::env::var("NOTYPE_UI_TEST").as_deref(), Ok("1"));
    assert_eq!(std::env::var("GTK_A11Y").as_deref(), Ok("atspi"));
    let _bus = Child(
        Command::new("/usr/libexec/at-spi-bus-launcher")
            .arg("--launch-immediately")
            .stdout(Stdio::null())
            .spawn()
            .unwrap(),
    );
    tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
        .unwrap()
        .block_on(async {
            let conn = Connection::session().await.unwrap();
            let bus = Proxy::new(&conn, "org.a11y.Bus", "/org/a11y/bus", "org.a11y.Bus")
                .await
                .unwrap();
            tokio::time::timeout(Duration::from_secs(5), async {
                loop {
                    if bus.call::<_, _, String>("GetAddress", &()).await.is_ok() {
                        break;
                    }
                    tokio::time::sleep(Duration::from_millis(20)).await;
                }
            })
            .await
            .unwrap();
            let integration = Integration::start();
            tokio::time::timeout(Duration::from_secs(5), async {
                while !integration.ready() {
                    tokio::time::sleep(Duration::from_millis(20)).await;
                }
            })
            .await
            .expect("Accessibility registration");
            let _child = Child(
                Command::new(std::env::current_exe().unwrap())
                    .args(["--ignored", "--exact", "gtk_fixture", "--nocapture"])
                    .env("NOTYPE_NATIVE_FIXTURE", "1")
                    .stdout(Stdio::null())
                    .spawn()
                    .unwrap(),
            );
            let control = Proxy::new(&conn, SERVICE, "/Control", "so.notype.NativeControl")
                .await
                .unwrap();
            tokio::time::timeout(Duration::from_secs(5), async {
                loop {
                    if control.call::<_, _, String>("Text", &()).await.is_ok() {
                        break;
                    }
                    tokio::time::sleep(Duration::from_millis(20)).await;
                }
            })
            .await
            .unwrap();
            tokio::time::sleep(Duration::from_millis(500)).await;
            if std::env::var("GDK_BACKEND").as_deref() == Ok("x11") {
                assert!(std::env::var("XAUTHORITY")
                    .unwrap()
                    .starts_with("/tmp/xvfb-run."));
                let status = Command::new("xdotool")
                    .args([
                        "search",
                        "--onlyvisible",
                        "--name",
                        "Synthetic Notype insertion target",
                        "windowfocus",
                        "--sync",
                    ])
                    .status()
                    .unwrap();
                assert!(
                    status.success(),
                    "Focus only the private synthetic X11 fixture"
                );
            }
            let _: () = control.call("Focus", &()).await.unwrap();
            tokio::time::sleep(Duration::from_millis(500)).await;
            let focus: (bool, bool) = control.call("State", &()).await.unwrap();
            assert_eq!(
                focus,
                (true, true),
                "Private compositor must provide actual keyboard focus"
            );
            let ticket = integration.prepare().expect("Real GTK focus event");
            let delivery = tokio::task::spawn_blocking(move || {
                ticket.deliver(" café 🦀".into(), Arc::new(AtomicBool::new(false)))
            })
            .await
            .unwrap();
            assert_eq!(
                delivery,
                Delivery::Inserted,
                "Real GTK field must accept and verify Unicode insertion"
            );
            tokio::time::sleep(Duration::from_millis(100)).await;
            let text: String = control.call("Text", &()).await.unwrap();
            assert_eq!(text, "αβ café 🦀");
            integration.stop();
        });
}

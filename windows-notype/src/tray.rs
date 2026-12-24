//! System-tray (notification area) adapter built on `tray-icon`/`muda`.
//!
//! The tray owns the app's background presence the way the macOS menu bar
//! and Linux StatusNotifier item do: left-click reopens the window,
//! double-click toggles dictation, and the menu offers Open /
//! Start-stop / Cancel / Quit. Events arrive on the crates' handler
//! threads, are queued for the UI thread (`poll`), and wake the UI thread
//! through the supplied waker so the app does not poll on a timer. Tray
//! creation failure is soft: the app still runs window-only.

use crate::{Error, Result};
use std::sync::{Arc, Mutex};

/// Wakes the UI thread (egui `request_repaint`) when a tray event arrives.
pub type Waker = Arc<dyn Fn() + Send + Sync>;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Action {
    Open,
    Typewriter,
    MiniTypewriter,
    Toggle,
    Cancel,
    Quit,
}

#[cfg(windows)]
pub struct Tray {
    _inner: tray_icon::TrayIcon,
    queue: Arc<Mutex<Vec<Action>>>,
}

#[cfg(windows)]
impl Tray {
    pub fn new(waker: Waker) -> Result<Self> {
        use muda::{Menu, MenuEvent, MenuItem};
        let menu = Menu::new();
        let mut ids: Vec<(muda::MenuId, Action)> = Vec::new();
        for (label, action) in [
            ("Open Notype", Action::Open),
            ("Open Typewriter", Action::Typewriter),
            ("Show Mini Typewriter", Action::MiniTypewriter),
            ("Start / stop dictation", Action::Toggle),
            ("Cancel dictation", Action::Cancel),
            ("Quit Notype", Action::Quit),
        ] {
            let item = MenuItem::new(label, true, None);
            menu.append(&item)
                .map_err(|_| Error::Invalid("Could not create the tray menu."))?;
            ids.push((item.id().clone(), action));
        }
        let icon = make_icon()?;
        let inner = tray_icon::TrayIconBuilder::new()
            .with_menu(Box::new(menu))
            .with_tooltip("Notype — voice dictation")
            .with_icon(icon)
            .build()
            .map_err(|_| Error::Invalid("Could not create the tray icon."))?;
        let queue: Arc<Mutex<Vec<Action>>> = Arc::new(Mutex::new(Vec::new()));

        // Route both event sources into our own queue and wake the UI
        // thread. The crates allow one handler per process; the app builds
        // one Tray, so install it here.
        {
            let ids = Arc::new(ids);
            let queue = queue.clone();
            let wake = waker.clone();
            MenuEvent::set_event_handler(Some(move |event: MenuEvent| {
                let action = ids
                    .iter()
                    .find(|(id, _)| id == event.id())
                    .map(|(_, action)| *action);
                if let Some(action) = action {
                    if let Ok(mut q) = queue.lock() {
                        q.push(action);
                    }
                    wake();
                }
            }));
        }
        {
            let queue = queue.clone();
            let wake = waker;
            tray_icon::TrayIconEvent::set_event_handler(Some(
                move |event: tray_icon::TrayIconEvent| {
                    use tray_icon::{MouseButton, MouseButtonState, TrayIconEvent};
                    let action = match event {
                        TrayIconEvent::Click {
                            button: MouseButton::Left,
                            button_state: MouseButtonState::Up,
                            ..
                        } => Some(Action::Open),
                        TrayIconEvent::DoubleClick {
                            button: MouseButton::Left,
                            ..
                        } => Some(Action::Toggle),
                        _ => None,
                    };
                    if let Some(action) = action {
                        if let Ok(mut q) = queue.lock() {
                            q.push(action);
                        }
                        wake();
                    }
                },
            ));
        }

        Ok(Self {
            _inner: inner,
            queue,
        })
    }

    pub fn set_status(&self, text: &str) {
        let _ = self._inner.set_tooltip(Some(text));
    }

    pub fn poll(&self) -> Vec<Action> {
        match self.queue.lock() {
            Ok(mut q) => q.drain(..).collect(),
            Err(_) => Vec::new(),
        }
    }
}

#[cfg(windows)]
fn make_icon() -> Result<tray_icon::Icon> {
    // 32x32 RGBA: warm-plum disc with a coral microphone capsule and stem,
    // generated in code so the crate needs no binary icon asset.
    const SIZE: u32 = 32;
    let mut rgba = vec![0u8; (SIZE * SIZE * 4) as usize];
    let px = |x: i32, y: i32| ((y as u32 * SIZE + x as u32) * 4) as usize;
    for y in 0..SIZE as i32 {
        for x in 0..SIZE as i32 {
            let dx = x - 16;
            let dy = y - 16;
            let i = px(x, y);
            if dx * dx + dy * dy <= 15 * 15 {
                rgba[i..i + 4].copy_from_slice(&[123, 58, 107, 255]); // plum
            }
            let mic = (13..=19).contains(&x) && (8..=20).contains(&y);
            let stem = (15..=17).contains(&x) && (20..=24).contains(&y);
            let base = (11..=21).contains(&x) && (23..=25).contains(&y);
            if mic || stem || base {
                rgba[i..i + 4].copy_from_slice(&[255, 127, 107, 255]); // coral
            }
        }
    }
    tray_icon::Icon::from_rgba(rgba, SIZE, SIZE)
        .map_err(|_| Error::Invalid("Could not create the tray icon."))
}

#[cfg(not(windows))]
pub struct Tray;

#[cfg(not(windows))]
impl Tray {
    pub fn new(_waker: Waker) -> Result<Self> {
        Err(Error::Invalid(
            "The tray icon is only supported on Windows.",
        ))
    }
    pub fn set_status(&self, _text: &str) {}
    pub fn poll(&self) -> Vec<Action> {
        Vec::new()
    }
}

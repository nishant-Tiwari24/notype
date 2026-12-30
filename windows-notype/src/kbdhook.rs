//! Global shortcut delivery via a `WH_KEYBOARD_LL_HOOK` thread.
//!
//! Windows exposes no desktop-portal broker like Linux's GlobalShortcuts
//! portal, and `RegisterHotKey` cannot express hold-to-talk (it has no
//! key-release event). A low-level keyboard hook on its own thread with
//! its own message pump is the documented Win32 mechanism for both:
//! key-down/key-up with modifier state, system-wide, no driver and no
//! admin rights. The hook is started and stopped explicitly from the UI
//! (never at startup), consumes only the two configured combinations
//! (it returns a non-zero result for those, so e.g. the Space in
//! `Ctrl+Alt+Space` never types), and forwards everything else untouched
//! via `CallNextHookEx`.
//!
//! Events are classified by the pure `hotkey` module and queued for the
//! UI thread, which alone touches widgets and the `Session` reducer —
//! the same thread discipline as the Linux portal adapter.

use crate::hotkey::{classify, Combo, RawKey};
use crate::shortcuts::Event;
use std::collections::VecDeque;
use std::sync::{Arc, Mutex};

pub type Sink = Arc<Mutex<VecDeque<Event>>>;
/// Wakes the UI thread (egui `request_repaint`) when hook events are queued,
/// so the app can rest instead of polling on a timer.
pub type Waker = Arc<dyn Fn() + Send + Sync>;

pub fn new_sink() -> Sink {
    Arc::new(Mutex::new(VecDeque::new()))
}

/// Handle to the hook thread. `stop` posts `WM_QUIT` to the thread's
/// message queue; dropping without stopping also requests the quit.
pub struct HookHandle {
    thread_id: u32,
    join: Option<std::thread::JoinHandle<()>>,
}

#[cfg(windows)]
mod imp {
    use super::*;
    use crate::{Error, Result};
    use std::sync::OnceLock;

    const WH_KEYBOARD_LL: i32 = 13;
    const WM_KEYDOWN: usize = 0x0100;
    const WM_KEYUP: usize = 0x0101;
    const WM_SYSKEYDOWN: usize = 0x0104;
    const WM_SYSKEYUP: usize = 0x0105;
    const WM_QUIT: u32 = 0x0012;
    const VK_SHIFT: i32 = 0x10;
    const VK_CONTROL: i32 = 0x11;
    const VK_MENU: i32 = 0x12;
    const VK_LSHIFT: i32 = 0xA0;
    const VK_RSHIFT: i32 = 0xA1;
    const VK_LCONTROL: i32 = 0xA2;
    const VK_RCONTROL: i32 = 0xA3;
    const VK_LMENU: i32 = 0xA4;
    const VK_RMENU: i32 = 0xA5;

    #[repr(C)]
    struct Msg {
        hwnd: usize,
        message: u32,
        wparam: usize,
        lparam: isize,
        time: u32,
        pt_x: i32,
        pt_y: i32,
    }
    #[repr(C)]
    struct KbdLlHookStruct {
        vk_code: u32,
        scan_code: u32,
        flags: u32,
        time: u32,
        extra_info: usize,
    }

    type HookProc = unsafe extern "system" fn(i32, usize, isize) -> isize;

    #[link(name = "user32")]
    extern "system" {
        fn SetWindowsHookExW(id_hook: i32, proc: HookProc, hmod: usize, thread_id: u32) -> usize;
        fn UnhookWindowsHookEx(hook: usize) -> i32;
        fn CallNextHookEx(hook: usize, code: i32, wparam: usize, lparam: isize) -> isize;
        fn GetMessageW(msg: *mut Msg, hwnd: usize, min: u32, max: u32) -> i32;
        fn PostThreadMessageW(thread_id: u32, msg: u32, wparam: usize, lparam: isize) -> i32;
        fn GetAsyncKeyState(vk: i32) -> i16;
        fn GetModuleHandleW(name: *const u16) -> usize;
        fn GetCurrentThreadId() -> u32;
    }

    struct Shared {
        hold: Combo,
        toggle: Combo,
        sink: Sink,
        waker: Waker,
    }
    static SHARED: OnceLock<Mutex<Shared>> = OnceLock::new();

    use std::sync::atomic::{AtomicBool, Ordering};
    static CTRL_DOWN: AtomicBool = AtomicBool::new(false);
    static ALT_DOWN: AtomicBool = AtomicBool::new(false);
    static SHIFT_DOWN: AtomicBool = AtomicBool::new(false);

    unsafe extern "system" fn hook_proc(code: i32, wparam: usize, lparam: isize) -> isize {
        if code < 0 || lparam == 0 {
            return CallNextHookEx(0, code, wparam, lparam);
        }
        let down = matches!(wparam, WM_KEYDOWN | WM_SYSKEYDOWN);
        let up = matches!(wparam, WM_KEYUP | WM_SYSKEYUP);
        if !down && !up {
            return CallNextHookEx(0, code, wparam, lparam);
        }
        let shared = SHARED.get();
        let Some(shared) = shared else {
            return CallNextHookEx(0, code, wparam, lparam);
        };
        let Ok(state) = shared.lock() else {
            return CallNextHookEx(0, code, wparam, lparam);
        };
        let kb = &*(lparam as *const KbdLlHookStruct);
        // Track modifier state ourselves: GetAsyncKeyState is unreliable
        // from the hook thread, so remember which modifiers are held.

        let raw = RawKey {
            vk: kb.vk_code,
            ctrl: CTRL_DOWN.load(Ordering::SeqCst),
            alt: ALT_DOWN.load(Ordering::SeqCst),
            shift: SHIFT_DOWN.load(Ordering::SeqCst),
            down,
        };
        if kb.vk_code == 0x20 && down {
            crate::diag::event(&format!(
                "space down: ctrl={} alt={} shift={} (hold requires c{}a{}s{}, toggle requires c{}a{}s{})",
                raw.ctrl,
                raw.alt,
                raw.shift,
                state.hold.ctrl,
                state.hold.alt,
                state.hold.shift,
                state.toggle.ctrl,
                state.toggle.alt,
                state.toggle.shift,
            ));
        }
        let (events, swallow) = classify(&state.hold, &state.toggle, &raw);
        if !events.is_empty() {
            if let Ok(mut queue) = state.sink.lock() {
                queue.extend(events);
            }
            // Wake the UI thread at once; the app does not poll while idle.
            (state.waker)();
        }
        if swallow {
            1
        } else {
            CallNextHookEx(0, code, wparam, lparam)
        }
    }

    pub fn start_inner(
        hold: Combo,
        toggle: Combo,
        sink: Sink,
        waker: Waker,
    ) -> Result<(u32, std::thread::JoinHandle<()>)> {
        let (ready_tx, ready_rx) = std::sync::mpsc::channel();
        let join = std::thread::spawn(move || {
            // Refresh on re-enable: the statics live for the process, the
            // combinations/sink/waker belong to the current session.
            match SHARED.get() {
                Some(shared) => {
                    if let Ok(mut state) = shared.lock() {
                        state.hold = hold;
                        state.toggle = toggle;
                        state.sink = sink;
                        state.waker = waker;
                    }
                }
                None => {
                    let _ = SHARED.set(Mutex::new(Shared {
                        hold,
                        toggle,
                        sink,
                        waker,
                    }));
                }
            }
            let hook = unsafe {
                SetWindowsHookExW(
                    WH_KEYBOARD_LL,
                    hook_proc,
                    GetModuleHandleW(std::ptr::null()),
                    0,
                )
            };
            if hook == 0 {
                let _ = ready_tx.send(Err(()));
                return;
            }
            let thread_id = unsafe { GetCurrentThreadId() };
            let _ = ready_tx.send(Ok(thread_id));
            let mut msg = Msg {
                hwnd: 0,
                message: 0,
                wparam: 0,
                lparam: 0,
                time: 0,
                pt_x: 0,
                pt_y: 0,
            };
            loop {
                let got = unsafe { GetMessageW(&mut msg, 0, 0, 0) };
                if got <= 0 || msg.message == WM_QUIT {
                    break;
                }
                // RetrieveMessage for LL hooks still needs Translate/Dispatch
                // no-ops skipped: the hook proc runs from kernel delivery,
                // not from this pump. Pump only exists so the hook thread
                // has a queue for WM_QUIT.
            }
            unsafe {
                UnhookWindowsHookEx(hook);
            }
        });
        match ready_rx.recv_timeout(std::time::Duration::from_secs(5)) {
            Ok(Ok(thread_id)) => Ok((thread_id, join)),
            _ => {
                let _ = join.join();
                Err(Error::Invalid(
                    "Could not install the global keyboard hook. Shortcuts stay off; use the Record button.",
                ))
            }
        }
    }

    pub fn post_quit(thread_id: u32) {
        unsafe {
            PostThreadMessageW(thread_id, WM_QUIT, 0, 0);
        }
    }
}

impl HookHandle {
    /// Spawn the hook thread for the two configured combinations.
    pub fn start(hold: Combo, toggle: Combo, sink: Sink, waker: Waker) -> crate::Result<Self> {
        #[cfg(windows)]
        {
            let (thread_id, join) = imp::start_inner(hold, toggle, sink, waker)?;
            Ok(Self {
                thread_id,
                join: Some(join),
            })
        }
        #[cfg(not(windows))]
        {
            let _ = (hold, toggle, sink, waker);
            Err(crate::Error::Invalid(
                "Global shortcuts are only supported on Windows.",
            ))
        }
    }

    pub fn stop(mut self) {
        #[cfg(windows)]
        imp::post_quit(self.thread_id);
        if let Some(join) = self.join.take() {
            let _ = join.join();
        }
    }
}

impl Drop for HookHandle {
    fn drop(&mut self) {
        #[cfg(windows)]
        imp::post_quit(self.thread_id);
        if let Some(join) = self.join.take() {
            let _ = join.join();
        }
    }
}

//! Opt-in explicit paste into the focused application.
//!
//! Windows has no AT-SPI-style verified field write that works across
//! arbitrary apps, so insertion is the desktop-conventional sequence used
//! by the macOS app's paste path: save the current clipboard text, put the
//! transcript on the clipboard, send `Ctrl+V` with `SendInput`, then
//! restore the previous clipboard contents — but only if the clipboard
//! still holds exactly the transcript (a later user copy is never
//! clobbered). The app calls this only when another app has focus (the
//! Notype window may be open in the background or hidden), so the paste
//! cannot land in Notype itself, and only when the user enabled
//! **Automatically paste into the focused app** and another app has focus
//! (the Notype window may be open in the background or hidden); when Notype
//! itself has focus the paste is skipped, so text never lands in Notype's
//! own fields. Otherwise the transcript stays in Notype's result box behind
//! an explicit Copy button. There is no retry: an unconfirmed paste leaves
//! the transcript available to copy.
//!
//! Clipboard text is user content: it is handled in memory only, never
//! logged, saved or sent anywhere.

use crate::{Error, Result};

/// Paste `text` into the currently focused app and restore the previous
/// clipboard text when it is safe to do so. Blocking (sleeps briefly for
/// the target app to consume the paste); call from a worker thread.
pub fn paste(text: &str) -> Result<()> {
    imp::paste(text, false)
}

pub fn paste_preserve(text: &str, preserve: bool) -> Result<()> {
    imp::paste(text, preserve)
}

/// Explicit Copy: put `text` on the clipboard and leave it there.
pub fn copy_text(text: &str) -> Result<()> {
    imp::copy_text(text)
}

/// True when the current foreground window belongs to this Notype process
/// (the main window or its overlay). Automatic paste is skipped then, so
/// Ctrl+V cannot land in Notype's own fields.
pub fn foreground_is_own_process() -> bool {
    imp::foreground_is_own_process()
}

#[cfg(windows)]
mod imp {
    use super::{Error, Result};
    use std::time::Duration;

    const VK_CONTROL: u16 = 0x11;
    const VK_V: u16 = 0x56;
    const KEYEVENTF_KEYUP: u32 = 0x0002;
    const INPUT_KEYBOARD: u32 = 1;

    #[repr(C)]
    struct KeybdInput {
        vk: u16,
        scan: u16,
        flags: u32,
        time: u32,
        extra_info: usize,
    }
    // `INPUT` is a union of MOUSEINPUT/KEYBDINPUT/HARDWAREINPUT. Only the
    // keyboard arm is ever populated; the struct is sized/padded to the
    // x64 `INPUT` (40 bytes) with explicit padding after `ty`.
    #[repr(C)]
    struct Input {
        ty: u32,
        _pad: u32,
        ki: KeybdInput,
        // The Win32 INPUT union is 32 bytes on x64 (MOUSEINPUT is the largest
        // arm); KEYBDINPUT only fills 24, so pad the tail to reach 40 total.
        _tail: u64,
    }
    // Win32 `INPUT` is 40 bytes on 64-bit Windows; SendInput rejects other sizes.
    #[cfg(target_pointer_width = "64")]
    const _: () = assert!(std::mem::size_of::<Input>() == 40);

    #[link(name = "user32")]
    extern "system" {
        fn SendInput(count: u32, inputs: *const Input, size: i32) -> u32;
        fn GetForegroundWindow() -> usize;
        fn GetWindowThreadProcessId(hwnd: usize, pid: *mut u32) -> u32;
    }

    #[link(name = "kernel32")]
    extern "system" {
        fn GetCurrentProcessId() -> u32;
    }

    pub fn foreground_is_own_process() -> bool {
        let hwnd = unsafe { GetForegroundWindow() };
        if hwnd == 0 {
            return false;
        }
        let mut pid: u32 = 0;
        unsafe {
            GetWindowThreadProcessId(hwnd, &mut pid);
        }
        pid != 0 && pid == unsafe { GetCurrentProcessId() }
    }

    fn send_key(vk: u16, keyup: bool) {
        let input = Input {
            ty: INPUT_KEYBOARD,
            _pad: 0,
            ki: KeybdInput {
                vk,
                scan: 0,
                flags: if keyup { KEYEVENTF_KEYUP } else { 0 },
                time: 0,
                extra_info: 0,
            },
            _tail: 0,
        };
        unsafe {
            SendInput(1, &input, std::mem::size_of::<Input>() as i32);
        }
    }

    fn send_ctrl_v() {
        send_key(VK_CONTROL, false);
        send_key(VK_V, false);
        send_key(VK_V, true);
        send_key(VK_CONTROL, true);
    }

    pub fn paste(text: &str, preserve: bool) -> Result<()> {
        // Never send dictated text into a password field, whatever path
        // asked for the paste.
        if crate::uia::password_field_focused() {
            return Err(Error::Invalid(
                "A password field is focused — paste skipped for safety.",
            ));
        }
        let mut clipboard = arboard::Clipboard::new().map_err(|_| {
            Error::Invalid("Clipboard is unavailable, so automatic insertion was skipped.")
        })?;
        let previous = clipboard.get_text().ok();
        clipboard.set_text(text.to_owned()).map_err(|_| {
            Error::Invalid("Clipboard is unavailable, so automatic insertion was skipped.")
        })?;
        send_ctrl_v();
        std::thread::sleep(Duration::from_millis(600));
        // Restore the previous clipboard unless the user asked to keep the
        // dictated text on it.
        if !preserve {
            if let Ok(current) = clipboard.get_text() {
                if current == text {
                    match &previous {
                        Some(old) => {
                            let _ = clipboard.set_text(old.clone());
                        }
                        None => {
                            let _ = clipboard.clear();
                        }
                    }
                }
            }
        }
        Ok(())
    }

    pub fn copy_text(text: &str) -> Result<()> {
        let mut clipboard = arboard::Clipboard::new().map_err(|_| {
            Error::Invalid("Clipboard is unavailable, so the result was not copied.")
        })?;
        clipboard
            .set_text(text.to_owned())
            .map_err(|_| Error::Invalid("Clipboard is unavailable, so the result was not copied."))
    }
}

#[cfg(not(windows))]
mod imp {
    use super::{Error, Result};
    pub fn paste(_text: &str, _preserve: bool) -> Result<()> {
        Err(Error::Invalid(
            "Automatic insertion is only supported on Windows.",
        ))
    }
    pub fn copy_text(_text: &str) -> Result<()> {
        Err(Error::Invalid("Clipboard is only supported on Windows."))
    }
    pub fn foreground_is_own_process() -> bool {
        false
    }
}

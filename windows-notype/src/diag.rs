//! Field diagnostics: timestamped status lines in `diag.log` next to the
//! settings (`%APPDATA%\notype\diag.log` on Windows). Used to debug hotkey,
//! recording and provider problems without a debugger. Never log secrets,
//! API keys or transcript text — statuses, counts and durations only.

use std::io::Write;
use std::sync::Mutex;
use std::time::{SystemTime, UNIX_EPOCH};

static LOCK: Mutex<()> = Mutex::new(());
/// Rotate once the log grows past this size so it cannot grow forever.
const MAX_LOG_BYTES: u64 = 256 * 1024;

/// Append one diagnostic line. Cheap and infallible: logging must never
/// break dictation, so every failure is ignored.
pub fn event(msg: &str) {
    let _guard = LOCK.lock().unwrap_or_else(|e| e.into_inner());
    let Ok(path) = crate::config::app_path("XDG_STATE_HOME", ".local/state", "diag.log") else {
        return;
    };
    if let Ok(meta) = std::fs::metadata(&path) {
        if meta.len() > MAX_LOG_BYTES {
            let _ = std::fs::remove_file(&path);
        }
    }
    let stamp = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0);
    if let Ok(mut file) = std::fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(&path)
    {
        let _ = writeln!(file, "{stamp} {msg}");
    }
}

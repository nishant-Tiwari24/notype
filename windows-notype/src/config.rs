use crate::{Error, Result};
use serde::{Deserialize, Serialize};
#[cfg(unix)]
use std::os::unix::fs::{DirBuilderExt, PermissionsExt};
use std::{
    fs,
    io::{Read, Write},
    path::{Path, PathBuf},
};
const MAX_CONFIG_BYTES: usize = 524_288;

#[derive(Clone, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct Config {
    pub schema: u32,
    pub transcription_url: String,
    pub cleanup_url: String,
    pub transcription_model: String,
    pub cleanup_model: String,
    pub language: String,
    pub output_language: String,
    pub microphone: String,
    pub exact_wording: bool,
    pub custom_prompt: String,
    pub vocabulary: Vec<String>,
    pub timeout_seconds: u64,
    pub save_history: bool,
    pub hold_shortcut: String,
    pub toggle_shortcut: String,
    pub setup_complete: bool,
    pub run_in_background: bool,
    pub recording_popup: bool,
    pub automatic_insertion: bool,
    /// Live dictation: while recording, cut the audio at pauses, transcribe
    /// each chunk and paste it at once. One toggle starts it and the next
    /// toggle stops it; no second press is needed to get the text.
    pub live_dictation: bool,
    /// Play a soft typewriter key click while the Result box types text.
    pub typing_sound: bool,
    /// Install the global hold/toggle keyboard hook at launch. Persisted so
    /// restarting the app does not silently disable dictation shortcuts.
    pub shortcuts_enabled: bool,
    /// When the cloud provider fails (rate limit, network), transcribe with
    /// the on-device whisper.cpp model instead, once it has been downloaded.
    pub local_fallback: bool,
    /// Paste into the window/field that was focused when recording started,
    /// rather than whatever happens to have focus when the text is ready.
    /// Off by default, matching the macOS opt-in.
    pub insert_original_field: bool,
    /// Send the focused app's name, window title and field name to the
    /// cleanup provider as extra context. Off by default: it discloses
    /// which app and window you dictated into.
    pub context_aware: bool,
    /// Edit Mode: when no source text is pasted manually, use the text that
    /// was selected in the target app at the moment recording started.
    pub edit_selection: bool,
    /// Keep the dictated text on the clipboard after an automatic paste
    /// instead of restoring the previous clipboard contents.
    pub preserve_clipboard: bool,
    pub frosted_glass: bool,
    /// Launch Notype when you sign in to Windows.
    pub launch_at_login: bool,
    /// Play a short alert sound on errors and cancellations.
    pub alert_sounds: bool,
    /// Keep a Bluetooth (Hands-Free) microphone warmed up so the first
    /// recording is not clipped.
    pub keep_bluetooth_mic_ready: bool,
    /// Lock a recording when you double-tap the hold shortcut, so you do
    /// not have to keep holding the key.
    pub double_tap_to_toggle: bool,
}
impl Default for Config {
    fn default() -> Self {
        Self {
            schema: 1,
            transcription_url: "https://api.groq.com/openai/v1".into(),
            cleanup_url: "https://api.groq.com/openai/v1".into(),
            transcription_model: "whisper-large-v3".into(),
            cleanup_model: "openai/gpt-oss-20b".into(),
            language: String::new(),
            output_language: String::new(),
            microphone: String::new(),
            exact_wording: false,
            custom_prompt: String::new(),
            vocabulary: vec![],
            timeout_seconds: 20,
            save_history: false,
            hold_shortcut: "CTRL+ALT+space".into(),
            toggle_shortcut: "CTRL+space".into(),
            setup_complete: false,
            run_in_background: true,
            recording_popup: true,
            automatic_insertion: true,
            live_dictation: true,
            typing_sound: true,
            shortcuts_enabled: true,
            local_fallback: true,
            insert_original_field: false,
            context_aware: false,
            edit_selection: false,
            preserve_clipboard: false,
            frosted_glass: false,
            launch_at_login: false,
            alert_sounds: false,
            keep_bluetooth_mic_ready: true,
            double_tap_to_toggle: false,
        }
    }
}
impl Config {
    pub fn validate(&self) -> Result<()> {
        if self.schema != 1 {
            return Err(Error::Invalid("Unsupported settings version."));
        }
        endpoint(&self.transcription_url, "audio/transcriptions")?;
        endpoint(&self.cleanup_url, "chat/completions")?;
        if !(1..=600).contains(&self.timeout_seconds) {
            return Err(Error::Invalid("Timeout must be 1–600 seconds."));
        }
        for model in [&self.transcription_model, &self.cleanup_model] {
            if model.trim().is_empty() || model.len() > 256 || model.chars().any(char::is_control) {
                return Err(Error::Invalid("Enter a valid provider model ID."));
            }
        }
        if self.custom_prompt.len() > 32_000
            || self.output_language.len() > 80
            || self.language.len() > 16
        {
            return Err(Error::Invalid("Prompt or language is too long."));
        }
        if self.microphone.len() > 1024 || self.microphone.chars().any(char::is_control) {
            return Err(Error::Invalid("Microphone identifier is invalid."));
        }
        if self.vocabulary.len() > 500
            || self
                .vocabulary
                .iter()
                .any(|w| w.trim().is_empty() || w.len() > 200 || w.chars().any(char::is_control))
        {
            return Err(Error::Invalid(
                "Vocabulary allows up to 500 terms of 200 bytes, one per line.",
            ));
        }
        if self.hold_shortcut.is_empty()
            || self.toggle_shortcut.is_empty()
            || self.hold_shortcut == self.toggle_shortcut
            || self.hold_shortcut.len() > 100
            || self.toggle_shortcut.len() > 100
            || self.hold_shortcut.chars().any(char::is_control)
            || self.toggle_shortcut.chars().any(char::is_control)
            || self.hold_shortcut.trim().is_empty()
            || self.toggle_shortcut.trim().is_empty()
        {
            return Err(Error::Invalid(
                "Choose two different shortcut combinations.",
            ));
        }
        Ok(())
    }
    pub fn load(path: &Path) -> Result<Self> {
        match fs::File::open(path) {
            Ok(file) => {
                let bytes = read_bounded(file, MAX_CONFIG_BYTES)?;
                let mut value: Self = serde_json::from_slice(&bytes).map_err(|_| {
                    Error::Invalid(
                        "Settings are invalid. Preserve the file and repair it before starting.",
                    )
                })?;
                // Older builds saved the three-modifier toggle default. Move
                // those settings to the shorter two-key default; custom
                // values are kept as they are.
                let shorter = Self::default().toggle_shortcut;
                if value
                    .toggle_shortcut
                    .eq_ignore_ascii_case("CTRL+ALT+SHIFT+space")
                    && !value.hold_shortcut.eq_ignore_ascii_case(&shorter)
                {
                    value.toggle_shortcut = shorter;
                }
                value.validate()?;
                Ok(value)
            }
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(Self::default()),
            Err(_) => Err(Error::Storage),
        }
    }
    pub fn save(&self, path: &Path) -> Result<()> {
        self.validate()?;
        let bytes = serde_json::to_vec_pretty(self).map_err(|_| Error::Storage)?;
        if bytes.len() > MAX_CONFIG_BYTES {
            return Err(Error::Storage);
        }
        atomic_save(path, &bytes)
    }
}
pub fn endpoint(base: &str, suffix: &str) -> Result<url::Url> {
    if base.len() > 2048 || base.chars().any(char::is_control) {
        return Err(Error::Invalid("Provider URL is invalid or too long."));
    }
    let mut url =
        url::Url::parse(base.trim()).map_err(|_| Error::Invalid("Provider URL is invalid."))?;
    let local = matches!(url.host_str(), Some("localhost" | "127.0.0.1" | "[::1]"));
    if (url.scheme() != "https" && !(url.scheme() == "http" && local))
        || url.host_str().is_none()
        || !url.username().is_empty()
        || url.password().is_some()
        || url.query().is_some()
        || url.fragment().is_some()
    {
        return Err(Error::Invalid(
            "Use HTTPS (or HTTP on localhost), without embedded credentials, query or fragment.",
        ));
    }
    url.set_path(&format!("{}/{}", url.path().trim_end_matches('/'), suffix));
    Ok(url)
}
pub fn read_bounded(reader: impl Read, limit: usize) -> Result<Vec<u8>> {
    let mut bytes = Vec::new();
    reader
        .take(limit as u64 + 1)
        .read_to_end(&mut bytes)
        .map_err(|_| Error::Storage)?;
    if bytes.len() > limit {
        return Err(Error::Storage);
    }
    Ok(bytes)
}
/// On Windows this is `%APPDATA%\notype\<file>` (falling back to
/// `%LOCALAPPDATA%`, then `%USERPROFILE%\AppData\Roaming`); elsewhere the
/// Linux port's XDG/`HOME` resolution is kept so the core stays testable.
/// `kind`/`fallback` are only used by the non-Windows resolution.
#[cfg(windows)]
pub fn app_path(_kind: &str, _fallback: &str, file: &str) -> Result<PathBuf> {
    for var in ["APPDATA", "LOCALAPPDATA"] {
        if let Some(root) = std::env::var_os(var)
            .map(PathBuf::from)
            .filter(|p| p.is_absolute())
        {
            return Ok(root.join("notype").join(file));
        }
    }
    let root = std::env::var_os("USERPROFILE")
        .map(PathBuf::from)
        .filter(|p| p.is_absolute())
        .ok_or(Error::Storage)?;
    Ok(root
        .join("AppData")
        .join("Roaming")
        .join("notype")
        .join(file))
}
#[cfg(not(windows))]
pub fn app_path(kind: &str, fallback: &str, file: &str) -> Result<PathBuf> {
    let root = std::env::var_os(kind)
        .map(PathBuf::from)
        .filter(|p| p.is_absolute())
        .or_else(|| std::env::var_os("HOME").map(|p| PathBuf::from(p).join(fallback)))
        .ok_or(Error::Storage)?;
    if !root.is_absolute() {
        return Err(Error::Storage);
    }
    Ok(root.join("notype").join(file))
}
pub fn config_path() -> Result<PathBuf> {
    app_path("XDG_CONFIG_HOME", ".config", "config.json")
}
pub fn history_path() -> Result<PathBuf> {
    app_path("XDG_DATA_HOME", ".local/share", "history.json")
}
pub fn atomic_save(path: &Path, bytes: &[u8]) -> Result<()> {
    let parent = path.parent().ok_or(Error::Storage)?;
    #[cfg(unix)]
    {
        fs::DirBuilder::new()
            .recursive(true)
            .mode(0o700)
            .create(parent)
            .map_err(|_| Error::Storage)?;
        let meta = fs::symlink_metadata(parent).map_err(|_| Error::Storage)?;
        if !meta.is_dir() || meta.permissions().mode() & 0o077 != 0 {
            return Err(Error::Invalid(
                "Notype's data directory must be private (mode 0700).",
            ));
        }
    }
    #[cfg(not(unix))]
    fs::create_dir_all(parent).map_err(|_| Error::Storage)?;
    let mut temp = tempfile::NamedTempFile::new_in(parent).map_err(|_| Error::Storage)?;
    temp.write_all(bytes)
        .and_then(|_| temp.as_file().sync_all())
        .map_err(|_| Error::Storage)?;
    temp.persist(path).map_err(|_| Error::Storage)?;
    #[cfg(unix)]
    fs::File::open(parent)
        .and_then(|f| f.sync_all())
        .map_err(|_| Error::Storage)?;
    Ok(())
}
pub fn vocabulary(text: &str) -> Vec<String> {
    let mut result = Vec::new();
    for term in text.split(',').map(str::trim).filter(|s| !s.is_empty()) {
        if !result.iter().any(|s: &String| s.eq_ignore_ascii_case(term)) {
            result.push(term.to_owned());
        }
    }
    result
}

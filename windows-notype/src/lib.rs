//! Notype for Windows — library crate.
//!
//! The portable core (`config`, `provider`, `pipeline`, `recording`,
//! `history`, `credentials`, `shortcuts`, `hotkey`) is shared logic ported
//! from the Linux implementation and builds without the `desktop` feature.
//! Desktop-only modules are gated the same way `linux/` gates `audio`,
//! `portal` and `capture`; on Windows they use `cpal` (WASAPI), a
//! `WH_KEYBOARD_LL_HOOK` thread, `SendInput` paste and Windows Credential
//! Manager, each with a `cfg(not(windows))` stub.

#[cfg(feature = "desktop")]
pub mod audio;
pub mod config;
pub mod credentials;
pub mod diag;
#[cfg(feature = "desktop")]
pub mod fallback;
pub mod history;
pub mod hotkey;
#[cfg(feature = "desktop")]
pub mod insertion;
#[cfg(feature = "desktop")]
pub mod kbdhook;
#[cfg(feature = "desktop")]
pub mod letters;
pub mod live;
#[cfg(feature = "desktop")]
pub mod local_asr;
pub mod pipeline;
pub mod provider;
pub mod recording;
#[cfg(feature = "desktop")]
pub mod security;
pub mod shortcuts;
#[cfg(feature = "desktop")]
pub mod tray;
#[cfg(feature = "desktop")]
pub mod typing_sound;
#[cfg(feature = "desktop")]
pub mod uia;

#[derive(Debug, thiserror::Error)]
pub enum Error {
    #[error("Dictation was cancelled. No further provider requests were sent.")]
    Cancelled,
    #[error("{0}")]
    Invalid(&'static str),
    #[error("Could not read or save local data. Check file access and free space.")]
    Storage,
    #[error("Provider connection failed or timed out. Check network, endpoint and timeout.")]
    Network,
    #[error("Provider returned HTTP {0}. Check credentials, model, quota and endpoint.")]
    Http(u16),
    #[error("Provider returned an invalid or oversized response.")]
    Response,
    #[error("Microphone unavailable, disconnected, or using an unsupported format.")]
    Audio,
    #[error("Windows Credential Manager is unavailable. Check that the credential service is running and retry.")]
    Secret,
}
pub type Result<T> = std::result::Result<T, Error>;

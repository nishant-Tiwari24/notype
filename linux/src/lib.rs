#[cfg(feature = "desktop")]
pub mod audio;
pub mod config;
pub mod credentials;
pub mod history;
pub mod pipeline;
#[cfg(feature = "desktop")]
pub mod portal;
pub mod provider;
pub mod recording;
#[cfg(feature = "desktop")]
pub mod security;
pub mod shortcuts;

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
    #[error("Secret Service is unavailable or locked. Unlock your desktop keyring and retry.")]
    Secret,
}
pub type Result<T> = std::result::Result<T, Error>;

#[cfg(feature = "desktop")]
pub mod capture;
#[cfg(feature = "desktop")]
pub mod insertion;
#[cfg(feature = "desktop")]
pub mod tray;

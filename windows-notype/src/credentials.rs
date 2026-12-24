//! Credential writes are explicit and scoped to the configured provider URL.
//! The adapter must never supply a plaintext fallback.
use crate::{config::Config, Error, Result};

pub trait Store {
    fn save(&self, endpoint: &str, key: &str) -> Result<()>;
    fn delete(&self, endpoint: &str) -> Result<()>;
}

pub fn save(store: &impl Store, config: &Config, transcription: &str, cleanup: &str) -> Result<()> {
    config.validate()?;
    if config.transcription_url == config.cleanup_url {
        if !transcription.is_empty() && !cleanup.is_empty() && transcription != cleanup {
            return Err(Error::Invalid("Both providers use the same URL. Enter one shared API key, or enter the same key in both fields."));
        }
        let key = if transcription.is_empty() {
            cleanup
        } else {
            transcription
        };
        if !key.is_empty() {
            store.save(&config.transcription_url, key)?;
        }
    } else {
        if !transcription.is_empty() {
            store.save(&config.transcription_url, transcription)?;
        }
        if !cleanup.is_empty() {
            store.save(&config.cleanup_url, cleanup)?;
        }
    }
    Ok(())
}

pub fn delete(store: &impl Store, config: &Config) -> Result<()> {
    store.delete(&config.transcription_url)?;
    if config.cleanup_url != config.transcription_url {
        store.delete(&config.cleanup_url)?;
    }
    Ok(())
}

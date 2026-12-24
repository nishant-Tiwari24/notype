//! Provider fallback: cloud first, on-device whisper.cpp second.
//!
//! Wraps `HttpProvider` so every transcription call tries the configured
//! endpoint and, only when that call fails (rate limit, timeout, network),
//! retries with the local model — but only if the offline model has already
//! been downloaded. Cleanup (`process`) always stays on the cloud provider:
//! there is no local language model, and the pipeline already keeps the raw
//! transcript with a warning when cleanup fails.

use crate::{
    config::Config,
    local_asr,
    provider::{HttpProvider, Provider},
    Result,
};

pub struct FallbackProvider {
    inner: HttpProvider,
    config: Config,
}

impl FallbackProvider {
    pub fn new(inner: HttpProvider, config: Config) -> Self {
        Self { inner, config }
    }
}

impl Provider for FallbackProvider {
    fn transcribe(&self, audio: Vec<u8>) -> Result<String> {
        match self.inner.transcribe(audio.clone()) {
            Ok(text) => Ok(text),
            Err(provider_error) => {
                if !self.config.local_fallback || !local_asr::ready() {
                    return Err(provider_error);
                }
                crate::diag::event(&format!(
                    "provider failed ({provider_error}); trying offline whisper"
                ));
                match local_asr::transcribe(&audio, &self.config.language) {
                    Ok(text) => {
                        crate::diag::event(&format!(
                            "offline whisper produced {} chars",
                            text.len()
                        ));
                        Ok(text)
                    }
                    Err(local_error) => {
                        crate::diag::event(&format!("offline whisper failed: {local_error}"));
                        Err(provider_error)
                    }
                }
            }
        }
    }

    fn process(&self, raw: &str, selected: Option<&str>, context: &str) -> Result<String> {
        self.inner.process(raw, selected, context)
    }
}

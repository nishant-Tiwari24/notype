use crate::{
    config::{atomic_save, read_bounded},
    Error, Result,
};
use serde::{Deserialize, Serialize};
use std::path::Path;
// JSON escaping can expand each input byte sixfold. Every accepted history must
// round-trip, even when all 100 bounded entries contain heavily escaped text.
const MAX_HISTORY_BYTES: usize = 20_000_000;
#[derive(Clone, Serialize, Deserialize)]
pub struct Entry {
    pub timestamp: u64,
    pub text: String,
}
#[derive(Default, Serialize, Deserialize)]
pub struct History {
    pub entries: Vec<Entry>,
}
impl History {
    pub fn load(path: &Path) -> Result<Self> {
        match std::fs::File::open(path) {
            Ok(f) => {
                let h: Self = serde_json::from_slice(&read_bounded(f, MAX_HISTORY_BYTES)?)
                    .map_err(|_| Error::Storage)?;
                if h.entries.len() > 100 || h.entries.iter().any(|e| e.text.len() > 32000) {
                    return Err(Error::Storage);
                }
                Ok(h)
            }
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(Self::default()),
            Err(_) => Err(Error::Storage),
        }
    }
    pub fn append(&mut self, text: &str) -> Result<()> {
        if text.trim().is_empty() || text.len() > 32000 {
            return Err(Error::Invalid("History text is empty or too long."));
        }
        self.entries.insert(
            0,
            Entry {
                timestamp: std::time::SystemTime::now()
                    .duration_since(std::time::UNIX_EPOCH)
                    .unwrap_or_default()
                    .as_secs(),
                text: text.into(),
            },
        );
        self.entries.truncate(100);
        Ok(())
    }
    pub fn save(&self, path: &Path) -> Result<()> {
        if self.entries.len() > 100 || self.entries.iter().any(|e| e.text.len() > 32000) {
            return Err(Error::Storage);
        }
        atomic_save(path, &serde_json::to_vec(self).map_err(|_| Error::Storage)?)
    }
}

use notype_linux::{
    config::Config,
    credentials::{self, Store},
    Error, Result,
};
use std::cell::RefCell;

#[derive(Default)]
struct MemoryStore {
    operations: RefCell<Vec<(String, String)>>,
    fail: bool,
}
impl Store for MemoryStore {
    fn save(&self, endpoint: &str, key: &str) -> Result<()> {
        if self.fail {
            return Err(Error::Secret);
        }
        self.operations
            .borrow_mut()
            .push((endpoint.into(), key.into()));
        Ok(())
    }
    fn delete(&self, endpoint: &str) -> Result<()> {
        self.operations
            .borrow_mut()
            .push((endpoint.into(), String::new()));
        Ok(())
    }
}
#[test]
fn shared_provider_conflicting_keys_never_overwrite_credentials() {
    let store = MemoryStore::default();
    assert!(credentials::save(&store, &Config::default(), "synthetic-a", "synthetic-b").is_err());
    assert!(store.operations.borrow().is_empty());
    credentials::save(&store, &Config::default(), "", "synthetic-b").unwrap();
    assert_eq!(store.operations.borrow().len(), 1);
    credentials::delete(&store, &Config::default()).unwrap();
    assert_eq!(store.operations.borrow().len(), 2);
}
#[test]
fn blank_keys_are_unchanged_and_new_hosts_never_inherit_old_keys() {
    let store = MemoryStore::default();
    let config = Config {
        cleanup_url: "https://example.com/v1".into(),
        ..Config::default()
    };
    credentials::save(&store, &config, "", "").unwrap();
    assert!(store.operations.borrow().is_empty());
    credentials::save(&store, &config, "synthetic-transcription", "").unwrap();
    assert_eq!(
        store.operations.borrow().as_slice(),
        &[(
            config.transcription_url.clone(),
            "synthetic-transcription".into()
        )]
    );
    credentials::save(&store, &config, "", "synthetic-cleanup").unwrap();
    assert_eq!(
        store.operations.borrow()[1],
        (config.cleanup_url.clone(), "synthetic-cleanup".into())
    );
}
#[test]
fn credential_backend_error_is_propagated_without_fallback() {
    let store = MemoryStore {
        fail: true,
        ..MemoryStore::default()
    };
    let result = credentials::save(&store, &Config::default(), "synthetic-key", "");
    assert!(matches!(result, Err(Error::Secret)));
    assert!(store.operations.borrow().is_empty());
}

use crate::{Error, Result};
use keyring::api::CredentialStoreApi;
use std::collections::HashMap;
pub struct DesktopStore;
impl crate::credentials::Store for DesktopStore {
    fn save(&self, endpoint: &str, key: &str) -> Result<()> {
        save(endpoint, key)
    }
    fn delete(&self, endpoint: &str) -> Result<()> {
        delete(endpoint)
    }
}
// Explicit Secret Service backend; never silently use a plaintext file or kernel keyring.
fn entry(endpoint: &str) -> Result<keyring::Entry> {
    // Keep the previous service/username/target attributes. Connect only during
    // explicit credential work, and bound bus authentication independently of UI.
    let store =
        secret_store::Store::new_with_configuration(&HashMap::from([("connect-timeout", "10")]))
            .map_err(|_| Error::Secret)?;
    store
        .build(
            "so.notype.linux",
            endpoint,
            Some(&HashMap::from([("target", "default")])),
        )
        .map_err(|_| Error::Secret)
}
pub fn load(endpoint: &str) -> Result<String> {
    match entry(endpoint)?.get_password() {
        Ok(s) => Ok(s),
        Err(keyring::Error::NoEntry) => Ok(String::new()),
        Err(_) => Err(Error::Secret),
    }
}
pub fn save(endpoint: &str, key: &str) -> Result<()> {
    entry(endpoint)?
        .set_password(key)
        .map_err(|_| Error::Secret)
}
pub fn delete(endpoint: &str) -> Result<()> {
    match entry(endpoint)?.delete_credential() {
        Ok(()) | Err(keyring::Error::NoEntry) => Ok(()),
        Err(_) => Err(Error::Secret),
    }
}

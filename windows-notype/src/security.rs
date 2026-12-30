//! Windows Credential Manager store, scoped to the provider URL.
//!
//! Mirrors the Linux explicit-store rule: credentials live only in the OS
//! vault (generic credentials here, Secret Service there) and there is no
//! plaintext-file fallback. Keys are never logged.

use crate::{Error, Result};

/// `credentials::Store` implementation used by the app (`DesktopStore`
/// parity with `linux/src/security.rs`).
pub struct DesktopStore;

impl crate::credentials::Store for DesktopStore {
    fn save(&self, endpoint: &str, key: &str) -> Result<()> {
        save(endpoint, key)
    }
    fn delete(&self, endpoint: &str) -> Result<()> {
        delete(endpoint)
    }
}

pub fn load(endpoint: &str) -> Result<String> {
    imp::load(endpoint)
}
pub fn save(endpoint: &str, key: &str) -> Result<()> {
    imp::save(endpoint, key)
}
pub fn delete(endpoint: &str) -> Result<()> {
    imp::delete(endpoint)
}

#[cfg(windows)]
mod imp {
    use super::{Error, Result};
    use std::os::windows::ffi::OsStrExt;
    use std::ptr;

    const CRED_TYPE_GENERIC: u32 = 1;
    const CRED_PERSIST_LOCAL_MACHINE: u32 = 2;
    const ERROR_NOT_FOUND: i32 = 1168;
    const USERNAME: &str = "notype";

    #[repr(C)]
    struct FileTime {
        low: u32,
        high: u32,
    }
    #[repr(C)]
    struct CredentialW {
        ty: u32,
        target_name: *const u16,
        comment: *const u16,
        last_written: FileTime,
        blob_size: u32,
        blob: *const u8,
        persist: u32,
        attribute_count: u32,
        attributes: *const u8,
        user_name: *const u16,
        cert_size: u32,
        cert_blob: *const u8,
    }

    #[link(name = "advapi32")]
    extern "system" {
        fn CredWriteW(credential: *const CredentialW, flags: u32) -> i32;
        fn CredReadW(
            target_name: *const u16,
            ty: u32,
            flags: u32,
            credential: *mut *mut CredentialW,
        ) -> i32;
        fn CredDeleteW(target_name: *const u16, ty: u32, flags: u32) -> i32;
        fn CredFree(buffer: *mut std::ffi::c_void);
    }

    fn wide(s: &str) -> Vec<u16> {
        std::ffi::OsStr::new(s)
            .encode_wide()
            .chain(std::iter::once(0))
            .collect()
    }
    fn target(endpoint: &str) -> Vec<u16> {
        wide(&format!("so.notype.windows/{endpoint}"))
    }
    fn last_error_is_not_found() -> bool {
        std::io::Error::last_os_error().raw_os_error() == Some(ERROR_NOT_FOUND)
    }

    pub fn load(endpoint: &str) -> Result<String> {
        let target = target(endpoint);
        let mut found: *mut CredentialW = ptr::null_mut();
        let ok = unsafe { CredReadW(target.as_ptr(), CRED_TYPE_GENERIC, 0, &mut found) };
        if ok == 0 {
            if last_error_is_not_found() {
                return Ok(String::new());
            }
            return Err(Error::Secret);
        }
        // Copy the blob out before freeing the OS-owned credential.
        let result = unsafe {
            let cred = &*found;
            if cred.blob.is_null() || cred.blob_size == 0 {
                Ok(String::new())
            } else {
                let bytes = std::slice::from_raw_parts(cred.blob, cred.blob_size as usize);
                String::from_utf8(bytes.to_vec()).map_err(|_| Error::Secret)
            }
        };
        unsafe { CredFree(found.cast()) };
        result
    }

    pub fn save(endpoint: &str, key: &str) -> Result<()> {
        let target = target(endpoint);
        let user = wide(USERNAME);
        let credential = CredentialW {
            ty: CRED_TYPE_GENERIC,
            target_name: target.as_ptr(),
            comment: ptr::null(),
            last_written: FileTime { low: 0, high: 0 },
            blob_size: key.len() as u32,
            blob: key.as_ptr(),
            persist: CRED_PERSIST_LOCAL_MACHINE,
            attribute_count: 0,
            attributes: ptr::null(),
            user_name: user.as_ptr(),
            cert_size: 0,
            cert_blob: ptr::null(),
        };
        if unsafe { CredWriteW(&credential, 0) } == 0 {
            return Err(Error::Secret);
        }
        Ok(())
    }

    pub fn delete(endpoint: &str) -> Result<()> {
        let target = target(endpoint);
        if unsafe { CredDeleteW(target.as_ptr(), CRED_TYPE_GENERIC, 0) } == 0
            && !last_error_is_not_found()
        {
            return Err(Error::Secret);
        }
        Ok(())
    }
}

#[cfg(not(windows))]
mod imp {
    use super::{Error, Result};
    pub fn load(_endpoint: &str) -> Result<String> {
        Err(Error::Secret)
    }
    pub fn save(_endpoint: &str, _key: &str) -> Result<()> {
        Err(Error::Secret)
    }
    pub fn delete(_endpoint: &str) -> Result<()> {
        Err(Error::Secret)
    }
}

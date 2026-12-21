#![cfg(feature = "desktop")]
use notype_linux::security;
use std::time::{Duration, Instant};

#[test]
#[ignore = "Requires isolated keyring: python3 tests/run_secret_service.py"]
fn encrypted_secret_service_roundtrip_overwrite_and_delete() {
    assert_eq!(std::env::var("NOTYPE_SECRET_TEST").as_deref(), Ok("1"));
    let data = std::env::var("XDG_DATA_HOME").unwrap();
    assert!(data.contains("notype-secret-test-"));
    assert!(std::env::var_os("DISPLAY").is_none());
    assert!(std::env::var_os("WAYLAND_DISPLAY").is_none());
    let endpoint = "https://synthetic.example.invalid/notype-secret-test";
    let deadline = Instant::now() + Duration::from_secs(10);
    loop {
        match security::load(endpoint) {
            Ok(value) => {
                assert!(value.is_empty());
                break;
            }
            Err(_) => {
                assert!(
                    Instant::now() < deadline,
                    "Private Secret Service did not start"
                );
                std::thread::sleep(Duration::from_millis(50));
            }
        }
    }
    security::save(endpoint, "synthetic-test-key-one").unwrap();
    assert_eq!(security::load(endpoint).unwrap(), "synthetic-test-key-one");
    security::save(endpoint, "synthetic-test-key-two").unwrap();
    assert_eq!(security::load(endpoint).unwrap(), "synthetic-test-key-two");
    security::delete(endpoint).unwrap();
    assert!(security::load(endpoint).unwrap().is_empty());
    security::delete(endpoint).unwrap();
}

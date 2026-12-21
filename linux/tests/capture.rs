#![cfg(feature = "desktop")]
use notype_linux::{
    capture::{Capture, CaptureDevice},
    Error, Result,
};
use std::{
    sync::{
        atomic::{AtomicBool, Ordering},
        mpsc, Arc,
    },
    time::{Duration, Instant},
};
struct Device {
    dropped: Arc<AtomicBool>,
    fail: Arc<AtomicBool>,
}
impl Drop for Device {
    fn drop(&mut self) {
        self.dropped.store(true, Ordering::Release);
    }
}
impl CaptureDevice for Device {
    fn frames(&self) -> usize {
        1600
    }
    fn full(&self) -> bool {
        false
    }
    fn failed(&self) -> bool {
        self.fail.load(Ordering::Acquire)
    }
    fn finish(self) -> Result<Vec<u8>> {
        Ok(vec![1, 2, 3])
    }
}
fn wait_until(check: impl Fn() -> bool) {
    let end = Instant::now() + Duration::from_secs(2);
    while !check() {
        assert!(Instant::now() < end);
        std::thread::sleep(Duration::from_millis(5));
    }
}
#[test]
fn slow_device_initialization_does_not_block_and_cancel_releases_device() {
    let dropped = Arc::new(AtomicBool::new(false));
    let flag = dropped.clone();
    let (go, wait) = mpsc::channel();
    let start = Instant::now();
    let capture = Capture::with_device(move || {
        wait.recv().unwrap();
        Ok(Device {
            dropped: flag,
            fail: Arc::new(AtomicBool::new(false)),
        })
    })
    .unwrap();
    assert!(start.elapsed() < Duration::from_millis(100));
    assert!(!capture.ready());
    drop(capture);
    go.send(()).unwrap();
    wait_until(|| dropped.load(Ordering::Acquire));
}
#[test]
fn early_stop_waits_for_start_then_releases_stream() {
    let dropped = Arc::new(AtomicBool::new(false));
    let flag = dropped.clone();
    let capture = Capture::with_device(move || {
        std::thread::sleep(Duration::from_millis(40));
        Ok(Device {
            dropped: flag,
            fail: Arc::new(AtomicBool::new(false)),
        })
    })
    .unwrap();
    assert_eq!(capture.stop().unwrap(), vec![1, 2, 3]);
    wait_until(|| dropped.load(Ordering::Acquire));
}
#[test]
fn disconnect_is_reported_and_resources_are_released() {
    let dropped = Arc::new(AtomicBool::new(false));
    let flag = dropped.clone();
    let fail = Arc::new(AtomicBool::new(false));
    let f = fail.clone();
    let capture = Capture::with_device(move || {
        Ok(Device {
            dropped: flag,
            fail: f,
        })
    })
    .unwrap();
    wait_until(|| capture.ready());
    fail.store(true, Ordering::Release);
    wait_until(|| capture.failed());
    wait_until(|| dropped.load(Ordering::Acquire));
    assert!(capture.stop().is_err());
}
#[test]
fn initialization_error_has_no_false_ready_state() {
    let capture = Capture::with_device(|| Err::<Device, _>(Error::Audio)).unwrap();
    wait_until(|| capture.failed());
    assert!(!capture.ready());
    assert!(capture.stop().is_err());
}

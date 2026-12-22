use crate::{
    recording::{pcm16, wav, MAX_SECONDS},
    Error, Result,
};
use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};
use std::sync::{
    atomic::{AtomicBool, AtomicUsize, Ordering},
    Arc, Mutex,
};
pub fn devices() -> Result<Vec<String>> {
    cpal::default_host()
        .input_devices()
        .map_err(|_| Error::Audio)?
        .map(|d| d.name().map_err(|_| Error::Audio))
        .collect()
}
pub struct Recorder {
    stream: cpal::Stream,
    samples: Arc<Mutex<Vec<i16>>>,
    failed: Arc<AtomicBool>,
    full: Arc<AtomicBool>,
    rate: u32,
    frames: Arc<AtomicUsize>,
}
impl Recorder {
    pub fn start(name: &str, warm_bluetooth: bool) -> Result<Self> {
        let host = cpal::default_host();
        // Pick the microphone fresh on every start: use the saved device when
        // it is present, otherwise fall back to the current default input
        // (e.g. the saved device was unplugged or the audio route changed).
        let device = if name.is_empty() {
            host.default_input_device()
        } else {
            let named = host.input_devices().ok().and_then(|devices| {
                devices
                    .into_iter()
                    .find(|d| d.name().is_ok_and(|n| n == name))
            });
            named.or_else(|| host.default_input_device())
        }
        .ok_or(Error::Audio)?;
        let device_name = device.name().unwrap_or_default();
        let device_name_lower = device_name.to_lowercase();
        let supported = device.default_input_config().map_err(|_| Error::Audio)?;
        let rate = supported.sample_rate().0;
        let channels = supported.channels() as usize;
        if !(8000..=192000).contains(&rate) || channels == 0 {
            return Err(Error::Audio);
        }
        let samples = Arc::new(Mutex::new(Vec::with_capacity(rate as usize * MAX_SECONDS)));
        let failed = Arc::new(AtomicBool::new(false));
        let full = Arc::new(AtomicBool::new(false));
        let frames = Arc::new(AtomicUsize::new(0));
        let config: cpal::StreamConfig = supported.clone().into();
        macro_rules! build {
            ($ty:ty, $convert:expr) => {{
                let samples = samples.clone();
                let full_cb = full.clone();
                let frames_cb = frames.clone();
                device.build_input_stream(
                    &config,
                    move |data: &[$ty], _| {
                        if let Ok(mut buffer) = samples.try_lock() {
                            frames_cb.fetch_add(data.len() / channels, Ordering::Relaxed);
                            for frame in data.chunks_exact(channels) {
                                if buffer.len() >= rate as usize * MAX_SECONDS {
                                    full_cb.store(true, Ordering::Relaxed);
                                    break;
                                }
                                buffer.push(pcm16(
                                    frame.iter().map($convert).sum::<f32>() / channels as f32,
                                ));
                            }
                        }
                        // If the UI thread is draining the buffer
                        // (`take_samples` for live dictation), drop this
                        // frame instead of calling it a device failure.
                    },
                    {
                        let failed = failed.clone();
                        move |_| {
                            failed.store(true, Ordering::Relaxed);
                        }
                    },
                    None,
                )
            }};
        }
        let stream = match supported.sample_format() {
            cpal::SampleFormat::F32 => build!(f32, |s: &f32| *s),
            cpal::SampleFormat::I16 => build!(i16, |s: &i16| *s as f32 / 32768.0),
            cpal::SampleFormat::U16 => build!(u16, |s: &u16| (*s as f32 - 32768.0) / 32768.0),
            _ => return Err(Error::Audio),
        }
        .map_err(|_| Error::Audio)?;
        stream.play().map_err(|_| Error::Audio)?;
        crate::diag::event(&format!("mic: '{device_name}' rate={rate} ch={channels}"));
        let recorder = Self {
            stream,
            samples,
            failed,
            full,
            rate,
            frames,
        };
        // Bluetooth headsets wake their hands-free link slowly, so the first
        // word is often clipped. Warm the link up and drop that audio, like
        // the macOS Bluetooth warm-up. Wired and built-in mics start at once.
        if warm_bluetooth
            && (device_name_lower.contains("bluetooth")
                || device_name_lower.contains("hands-free")
                || device_name_lower.contains("handsfree"))
        {
            std::thread::sleep(std::time::Duration::from_millis(400));
            let _ = recorder.take_samples();
        }
        Ok(recorder)
    }
    pub fn frames(&self) -> usize {
        self.frames.load(Ordering::Relaxed)
    }
    pub fn failed(&self) -> bool {
        self.failed.load(Ordering::Relaxed)
    }
    pub fn full(&self) -> bool {
        self.full.load(Ordering::Relaxed)
    }
    /// Sample rate of the captured mono stream, in Hz.
    pub fn rate(&self) -> u32 {
        self.rate
    }
    /// Take the samples captured since the last call and keep recording.
    /// Live dictation uses this to cut chunks without stopping the stream.
    pub fn take_samples(&self) -> Vec<i16> {
        match self.samples.lock() {
            Ok(mut buffer) => std::mem::take(&mut *buffer),
            Err(_) => Vec::new(),
        }
    }
    pub fn stop(self) -> Result<Vec<u8>> {
        drop(self.stream);
        if self.failed.load(Ordering::Relaxed) {
            return Err(Error::Audio);
        }
        wav(&self.samples.lock().map_err(|_| Error::Audio)?, self.rate)
    }
}

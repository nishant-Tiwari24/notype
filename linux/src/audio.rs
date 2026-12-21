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
    pub fn start(name: &str) -> Result<Self> {
        let host = cpal::default_host();
        let device = if name.is_empty() {
            host.default_input_device()
        } else {
            host.input_devices()
                .map_err(|_| Error::Audio)?
                .find(|d| d.name().is_ok_and(|n| n == name))
        }
        .ok_or(Error::Audio)?;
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
                let failed_cb = failed.clone();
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
                        } else {
                            failed_cb.store(true, Ordering::Relaxed);
                        }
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
        Ok(Self {
            stream,
            samples,
            failed,
            full,
            rate,
            frames,
        })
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
    pub fn stop(self) -> Result<Vec<u8>> {
        drop(self.stream);
        if self.failed.load(Ordering::Relaxed) {
            return Err(Error::Audio);
        }
        wav(&self.samples.lock().map_err(|_| Error::Audio)?, self.rate)
    }
}

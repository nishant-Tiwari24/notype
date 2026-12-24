//! Synthesized typewriter sounds: a short wooden key strike and a metal
//! bell. The WAV images are generated in memory and played with the Windows
//! PlaySound API, so no audio files ship with the app.

#[cfg(not(windows))]
pub fn key() {}

#[cfg(not(windows))]
pub fn bell() {}

#[cfg(windows)]
pub fn key() {
    imp::key();
}

#[cfg(windows)]
pub fn bell() {
    imp::bell();
}

#[cfg(windows)]
mod imp {
    use crate::recording::pcm16;
    use std::sync::OnceLock;

    #[link(name = "winmm")]
    extern "system" {
        fn PlaySoundW(sound: *const u8, module: *mut std::ffi::c_void, flags: u32) -> i32;
    }

    const SND_ASYNC: u32 = 0x0001;
    const SND_NODEFAULT: u32 = 0x0002;
    const SND_MEMORY: u32 = 0x0004;
    const RATE: u32 = 22050;
    const TAU: f32 = std::f32::consts::TAU;

    static CLICK: OnceLock<Vec<u8>> = OnceLock::new();
    static BELL: OnceLock<Vec<u8>> = OnceLock::new();

    fn play(bytes: &'static Vec<u8>) {
        unsafe {
            PlaySoundW(
                bytes.as_ptr(),
                std::ptr::null_mut(),
                SND_MEMORY | SND_ASYNC | SND_NODEFAULT,
            );
        }
    }

    pub fn key() {
        play(CLICK.get_or_init(build_click));
    }

    pub fn bell() {
        play(BELL.get_or_init(build_bell));
    }

    fn wav(samples: &[i16]) -> Vec<u8> {
        let size = (samples.len() * 2) as u32;
        let mut out = Vec::with_capacity(samples.len() * 2 + 44);
        out.extend(b"RIFF");
        out.extend((36 + size).to_le_bytes());
        out.extend(b"WAVEfmt ");
        out.extend(16u32.to_le_bytes());
        out.extend(1u16.to_le_bytes());
        out.extend(1u16.to_le_bytes());
        out.extend(RATE.to_le_bytes());
        out.extend((RATE * 2).to_le_bytes());
        out.extend(2u16.to_le_bytes());
        out.extend(16u16.to_le_bytes());
        out.extend(b"data");
        out.extend(size.to_le_bytes());
        for sample in samples {
            out.extend(sample.to_le_bytes());
        }
        out
    }

    /// A short key strike: filtered noise plus a low thump, 12 ms.
    fn build_click() -> Vec<u8> {
        let count = (RATE as f32 * 0.012) as usize;
        let mut rng = 0x1234_5678u32;
        let mut samples = Vec::with_capacity(count);
        for index in 0..count {
            rng = rng.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
            let noise = ((rng >> 16) as i32 - 32768) as f32 / 32768.0;
            let time = index as f32 / RATE as f32;
            let strike = (-time / 0.003).exp();
            let thump = (time * 180.0 * TAU).sin() * (-time / 0.008).exp();
            samples.push(pcm16(noise * 0.5 * strike + thump * 0.4));
        }
        wav(&samples)
    }

    /// A typewriter bell: two high tones with a soft decay, 0.55 s.
    fn build_bell() -> Vec<u8> {
        let count = (RATE as f32 * 0.55) as usize;
        let mut samples = Vec::with_capacity(count);
        for index in 0..count {
            let time = index as f32 / RATE as f32;
            let decay = (-time / 0.18).exp();
            let tone = (time * 2050.0 * TAU).sin() * 0.5 + (time * 3070.0 * TAU).sin() * 0.25;
            samples.push(pcm16(tone * decay));
        }
        wav(&samples)
    }
}

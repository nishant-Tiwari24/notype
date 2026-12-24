//! On-device speech-to-text fallback based on whisper.cpp.
//!
//! When the cloud provider fails (rate limit, network outage), dictation
//! can still be transcribed locally: a small whisper.cpp binary plus the
//! `ggml-base.en` model are downloaded once into the Notype data folder
//! (`local-asr/`), then each recording is resampled to 16 kHz mono and run
//! through `whisper-cli`. Nothing leaves the machine in this path.
//!
//! The download is ~180 MB total, so it is explicit: the settings window
//! has a "Download offline speech model" button, and transcription only
//! uses the local engine once both files are present.

use crate::{config::app_path, Error, Result};
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::Mutex;
use std::time::{Duration, Instant};

/// whisper.cpp release that still ships prebuilt Windows binaries.
const BIN_URL: &str =
    "https://github.com/ggml-org/whisper.cpp/releases/download/v1.8.3/whisper-bin-x64.zip";
/// English base model (~148 MB) — the offline model.
const MODEL_URL: &str =
    "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base.en.bin";
const MODEL_NAME: &str = "ggml-base.en.bin";
/// whisper-cli can take a while on long audio on CPU; do not wait forever.
const CLI_TIMEOUT: Duration = Duration::from_secs(300);

fn dir() -> Result<PathBuf> {
    app_path("XDG_DATA_HOME", ".local/share", "local-asr")
}

fn model_path() -> Result<PathBuf> {
    Ok(dir()?.join(MODEL_NAME))
}

/// Locate the whisper-cli executable inside the extracted bundle. The zip
/// layout has changed between releases, so search recursively — but prefer
/// `whisper-cli` over the deprecated `main` stub, which only prints a
/// deprecation warning and exits 1.
fn exe_path() -> Option<PathBuf> {
    let root = dir().ok()?.join("whisper");
    let mut stack = vec![root];
    let mut fallback: Option<PathBuf> = None;
    while let Some(dir) = stack.pop() {
        let Ok(entries) = std::fs::read_dir(&dir) else {
            continue;
        };
        for entry in entries.flatten() {
            let path = entry.path();
            if path.is_dir() {
                stack.push(path);
                continue;
            }
            let Some(name) = path.file_name().and_then(|n| n.to_str()) else {
                continue;
            };
            let lower = name.to_lowercase();
            if lower == "whisper-cli.exe" || lower == "whisper-cli" {
                return Some(path);
            }
            if (lower == "main.exe" || lower == "main") && fallback.is_none() {
                fallback = Some(path);
            }
        }
    }
    fallback
}

/// True when the binary bundle and at least one model are on disk.
pub fn ready() -> bool {
    exe_path().is_some() && dir().is_ok_and(|d| d.join(MODEL_NAME).exists())
}

/// One-line description for the settings UI.
pub fn status_text() -> String {
    if !ready() {
        return "Offline model not downloaded yet.".into();
    }
    "Offline model ready (whisper.cpp base, ~148 MB).".into()
}

/// Download the binary bundle and model if missing. Blocks for the whole
/// download (~180 MB); call from a worker thread. Safe to call twice —
/// a process-wide lock serializes concurrent attempts and finished files
/// are never re-downloaded.
pub fn ensure() -> Result<()> {
    static LOCK: Mutex<()> = Mutex::new(());
    let _guard = LOCK.lock().unwrap_or_else(|e| e.into_inner());
    let dir = dir()?;
    std::fs::create_dir_all(&dir).map_err(|_| Error::Storage)?;
    if !dir.join(MODEL_NAME).exists() {
        let model = dir.join(MODEL_NAME);
        crate::diag::event("local-asr: downloading whisper model (~148 MB)");
        download(MODEL_URL, &model)?;
        crate::diag::event("local-asr: model downloaded");
    }
    if exe_path().is_none() {
        crate::diag::event("local-asr: downloading whisper.cpp binaries");
        let zip_path = dir.join("whisper-bin.zip");
        download(BIN_URL, &zip_path)?;
        let dest = dir.join("whisper");
        extract_zip(&zip_path, &dest)?;
        let _ = std::fs::remove_file(&zip_path);
        if exe_path().is_none() {
            return Err(Error::Invalid(
                "The whisper.cpp download did not contain a runnable binary.",
            ));
        }
        crate::diag::event("local-asr: binaries ready");
    }
    Ok(())
}

fn download(url: &str, dest: &Path) -> Result<()> {
    let client = reqwest::blocking::Client::builder()
        .timeout(Duration::from_secs(600))
        .connect_timeout(Duration::from_secs(15))
        .build()
        .map_err(|_| Error::Network)?;
    let response = client.get(url).send().map_err(|_| Error::Network)?;
    if !response.status().is_success() {
        return Err(Error::Http(response.status().as_u16()));
    }
    let part = dest.with_extension("part");
    let mut file = std::fs::File::create(&part).map_err(|_| Error::Storage)?;
    let mut response = response;
    std::io::copy(&mut response, &mut file).map_err(|_| Error::Network)?;
    file.sync_all().map_err(|_| Error::Storage)?;
    drop(file);
    std::fs::rename(&part, dest).map_err(|_| Error::Storage)?;
    Ok(())
}

fn extract_zip(zip_path: &Path, dest: &Path) -> Result<()> {
    let file = std::fs::File::open(zip_path).map_err(|_| Error::Storage)?;
    let mut archive = zip::ZipArchive::new(file).map_err(|_| Error::Storage)?;
    for i in 0..archive.len() {
        let mut entry = archive.by_index(i).map_err(|_| Error::Storage)?;
        let Some(rel) = entry.enclosed_name() else {
            continue;
        };
        let out = dest.join(rel);
        if entry.is_dir() {
            std::fs::create_dir_all(&out).map_err(|_| Error::Storage)?;
        } else {
            if let Some(parent) = out.parent() {
                std::fs::create_dir_all(parent).map_err(|_| Error::Storage)?;
            }
            let mut target = std::fs::File::create(&out).map_err(|_| Error::Storage)?;
            std::io::copy(&mut entry, &mut target).map_err(|_| Error::Storage)?;
        }
    }
    Ok(())
}

/// Decode the canonical 44-byte-header PCM16 WAV this app produces (and
/// any plain PCM16 WAV) back into samples and sample rate.
fn decode_wav(bytes: &[u8]) -> Option<(Vec<i16>, u32)> {
    if bytes.len() < 44 || &bytes[0..4] != b"RIFF" || &bytes[8..12] != b"WAVE" {
        return None;
    }
    let mut rate = 0u32;
    let mut data: Option<&[u8]> = None;
    let mut i = 12usize;
    while i + 8 <= bytes.len() {
        let id = &bytes[i..i + 4];
        let size = u32::from_le_bytes(bytes[i + 4..i + 8].try_into().ok()?) as usize;
        let body = i + 8;
        if body + size > bytes.len() {
            break;
        }
        match id {
            b"fmt " if size >= 16 => {
                rate = u32::from_le_bytes(bytes[body + 4..body + 8].try_into().ok()?);
            }
            b"data" => data = Some(&bytes[body..body + size]),
            _ => {}
        }
        i = body + size + (size & 1);
    }
    let data = data?;
    let samples = data
        .chunks_exact(2)
        .map(|c| i16::from_le_bytes([c[0], c[1]]))
        .collect();
    Some((samples, rate))
}

/// Linear-interpolation resample to 16 kHz, the only rate whisper.cpp
/// accepts.
fn resample_16k(samples: &[i16], rate: u32) -> Vec<i16> {
    if rate == 0 || rate == 16000 {
        return samples.to_vec();
    }
    let ratio = rate as f64 / 16000.0;
    let count = (samples.len() as f64 / ratio).floor() as usize;
    let mut out = Vec::with_capacity(count);
    for i in 0..count {
        let pos = i as f64 * ratio;
        let a = pos.floor() as usize;
        let frac = pos - a as f64;
        let s0 = samples.get(a).copied().unwrap_or(0) as f64;
        let s1 = samples.get(a + 1).copied().unwrap_or(0) as f64;
        out.push((s0 + (s1 - s0) * frac).round().clamp(-32768.0, 32767.0) as i16);
    }
    out
}

/// Transcribe a WAV file (any sample rate, PCM16 mono) with the local
/// model. Blocks for the duration of the whisper run.
pub fn transcribe(wav: &[u8], language: &str) -> Result<String> {
    if !ready() {
        return Err(Error::Invalid(
            "Offline speech model is not downloaded yet.",
        ));
    }
    let (samples, rate) = decode_wav(wav).ok_or(Error::Invalid(
        "Could not decode the recording for offline transcription.",
    ))?;
    let pcm = resample_16k(&samples, rate);
    // Reuse the WAV writer: it enforces the length floor and rejects
    // silent buffers, matching the cloud path's behaviour.
    let audio = crate::recording::wav(&pcm, 16000)?;
    let exe = exe_path().ok_or(Error::Invalid("whisper-cli binary is missing."))?;
    let model = model_path()?;
    let work = dir()?.join(format!("run-{}", std::process::id()));
    std::fs::create_dir_all(&work).map_err(|_| Error::Storage)?;
    let input = work.join("in.wav");
    let outbase = work.join("out");
    std::fs::write(&input, &audio).map_err(|_| Error::Storage)?;
    // JSON output only: the -ot text writer crashes this whisper.cpp
    // build (0xC0000409), and stdout is discarded anyway.
    let mut args: Vec<String> = vec![
        "-m".into(),
        model.to_string_lossy().into_owned(),
        "-f".into(),
        input.to_string_lossy().into_owned(),
        "-of".into(),
        outbase.to_string_lossy().into_owned(),
        "-oj".into(),
        "-t".into(),
        "4".into(),
    ];
    if !language.trim().is_empty() {
        args.push("-l".into());
        args.push(language.trim().to_owned());
    }
    let stderr_path = work.join("stderr.txt");
    let stdout_path = work.join("stdout.txt");
    let stderr_file = std::fs::File::create(&stderr_path).map_err(|_| Error::Storage)?;
    let stdout_file = std::fs::File::create(&stdout_path).map_err(|_| Error::Storage)?;
    let mut child = Command::new(&exe)
        .args(&args)
        .stdout(std::process::Stdio::from(stdout_file))
        .stderr(std::process::Stdio::from(stderr_file))
        .spawn()
        .map_err(|_| Error::Invalid("Could not start the offline speech engine."))?;
    let deadline = Instant::now() + CLI_TIMEOUT;
    let status = loop {
        match child.try_wait() {
            Ok(Some(status)) => break Ok(status),
            Ok(None) if Instant::now() < deadline => {
                std::thread::sleep(Duration::from_millis(100));
            }
            Ok(None) => {
                let _ = child.kill();
                let _ = child.wait();
                break Err(());
            }
            Err(_) => break Err(()),
        }
    };
    let text = match status {
        Ok(s) if s.success() => read_output(&outbase),
        other => {
            let detail = match other {
                Ok(s) => format!("exit={s}"),
                Err(()) => "timeout".to_string(),
            };
            crate::diag::event(&format!("whisper-cli {detail}"));
            Err(())
        }
    };
    if text.is_err() {
        // whisper-cli reports argument and file errors on stdout, not
        // stderr — keep the failed input for inspection and log both.
        let _ = std::fs::copy(&input, dir()?.join("failed-input.wav"));
        for (label, path) in [("stdout", &stdout_path), ("stderr", &stderr_path)] {
            if let Ok(output) = std::fs::read_to_string(path) {
                let tail: String = output
                    .lines()
                    .rev()
                    .take(6)
                    .collect::<Vec<_>>()
                    .into_iter()
                    .rev()
                    .collect::<Vec<_>>()
                    .join(" | ");
                if !tail.trim().is_empty() {
                    crate::diag::event(&format!(
                        "whisper-cli {label}: {}",
                        &tail[..tail.len().min(400)]
                    ));
                }
            }
        }
        crate::diag::event(&format!(
            "whisper-cli outputs: json={} txt={}",
            outbase.with_extension("json").exists(),
            outbase.with_extension("txt").exists()
        ));
    }
    let _ = std::fs::remove_dir_all(&work);
    match text {
        Ok(text) => Ok(clean_non_speech(&text)),
        Err(()) => Err(Error::Invalid("Offline transcription failed or timed out.")),
    }
}

/// whisper.cpp emits non-speech tokens like `[BLANK_AUDIO]`, `[Music]` or
/// `(applause)` for silence and background noise. Strip bracketed tokens so
/// they never leak into the transcript; real dictated text essentially
/// never contains them.
fn clean_non_speech(text: &str) -> String {
    text.split_whitespace()
        .filter(|word| {
            !(word.starts_with('[') && word.contains(']'))
                && !(word.starts_with('(') && word.contains(')'))
        })
        .collect::<Vec<_>>()
        .join(" ")
}

/// Prefer the JSON output (`transcription[].text`), fall back to the
/// plain-text file whisper-cli writes next to it.
fn read_output(outbase: &Path) -> std::result::Result<String, ()> {
    let json_path = outbase.with_extension("json");
    if let Ok(bytes) = std::fs::read(&json_path) {
        if let Ok(value) = serde_json::from_slice::<serde_json::Value>(&bytes) {
            if let Some(segments) = value["transcription"].as_array() {
                let text: String = segments
                    .iter()
                    .filter_map(|s| s["text"].as_str())
                    .collect::<Vec<_>>()
                    .join(" ");
                return Ok(text.split_whitespace().collect::<Vec<_>>().join(" "));
            }
        }
    }
    let txt_path = outbase.with_extension("txt");
    match std::fs::read_to_string(&txt_path) {
        Ok(text) => Ok(text.trim().to_owned()),
        Err(_) => Err(()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn decodes_canonical_wav() {
        let samples = [0i16, 1000, -1000, 500];
        let mut wav = Vec::new();
        let data_len = (samples.len() * 2) as u32;
        wav.extend(b"RIFF");
        wav.extend((36 + data_len).to_le_bytes());
        wav.extend(b"WAVEfmt ");
        wav.extend(16u32.to_le_bytes());
        wav.extend(1u16.to_le_bytes());
        wav.extend(1u16.to_le_bytes());
        wav.extend(48000u32.to_le_bytes());
        wav.extend((48000u32 * 2).to_le_bytes());
        wav.extend(2u16.to_le_bytes());
        wav.extend(16u16.to_le_bytes());
        wav.extend(b"data");
        wav.extend(data_len.to_le_bytes());
        for s in samples {
            wav.extend(s.to_le_bytes());
        }
        let (decoded, rate) = decode_wav(&wav).expect("wav decodes");
        assert_eq!(rate, 48000);
        assert_eq!(decoded, samples);
    }

    #[test]
    fn strips_non_speech_tokens() {
        assert_eq!(
            clean_non_speech("I am Sam. [BLANK_AUDIO] (applause) done"),
            "I am Sam. done"
        );
        assert_eq!(clean_non_speech("hello world"), "hello world");
    }

    #[test]
    fn resamples_down_to_16k() {
        // 3 samples at 48 kHz -> 1 sample at 16 kHz.
        let out = resample_16k(&[1000, 2000, 3000], 48000);
        assert_eq!(out.len(), 1);
        assert!((out[0] - 1000).abs() <= 500);
    }
}

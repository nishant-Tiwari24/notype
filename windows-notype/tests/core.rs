//! Core tests for the Windows port. Synthetic fixtures only; no live
//! provider, microphone, clipboard, credential vault or keyboard hook is
//! touched — platform layers sit behind the `desktop` feature and are
//! exercised manually on Windows (see docs/windows-notype/TESTING.md).

use notype_windows::{
    config::{endpoint, Config},
    credentials::{self, Store},
    history::History,
    hotkey::{classify, parse, Combo, RawKey},
    pipeline,
    provider::{self, Provider},
    recording::{pcm16, wav, Lifecycle, Phase},
    shortcuts::{Action, Event, Session},
    Error,
};
use serde_json::json;
use std::sync::{
    atomic::{AtomicBool, AtomicUsize, Ordering},
    Mutex,
};

// ---------- config ----------

#[test]
fn defaults_match_groq_and_validate() {
    let config = Config::default();
    assert_eq!(config.transcription_url, "https://api.groq.com/openai/v1");
    assert_eq!(config.transcription_model, "whisper-large-v3");
    assert_eq!(config.cleanup_model, "openai/gpt-oss-20b");
    config.validate().unwrap();
}

#[test]
fn endpoint_requires_https_except_loopback() {
    let ok = endpoint("https://api.groq.com/openai/v1", "audio/transcriptions").unwrap();
    assert_eq!(
        ok.as_str(),
        "https://api.groq.com/openai/v1/audio/transcriptions"
    );
    let local = endpoint("http://localhost:11434/v1/", "chat/completions").unwrap();
    assert_eq!(local.as_str(), "http://localhost:11434/v1/chat/completions");
    assert!(endpoint("http://example.com/v1", "chat/completions").is_err());
    assert!(endpoint("https://user:pw@example.com/v1", "chat/completions").is_err());
    assert!(endpoint("https://example.com/v1?x=1", "chat/completions").is_err());
}

#[test]
fn config_round_trips_through_disk() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("config.json");
    let config = Config {
        vocabulary: vec!["Notype".into()],
        ..Default::default()
    };
    config.save(&path).unwrap();
    let loaded = Config::load(&path).unwrap();
    assert_eq!(loaded.vocabulary, vec!["Notype".to_string()]);
    assert_eq!(loaded.cleanup_model, config.cleanup_model);
}

#[test]
fn corrupt_config_is_an_error_not_a_default() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("config.json");
    std::fs::write(&path, b"{not json").unwrap();
    assert!(matches!(Config::load(&path), Err(Error::Invalid(_))));
}

// ---------- provider pure helpers ----------

#[test]
fn response_format_matches_whisper_models() {
    assert_eq!(
        provider::response_format("whisper-large-v3"),
        "verbose_json"
    );
    assert_eq!(provider::response_format("whisper-1"), "verbose_json");
    assert_eq!(provider::response_format("large-v3-turbo"), "json");
}

#[test]
fn stock_phrase_with_no_speech_evidence_is_dropped() {
    let value = json!({
        "text": "Thank you for watching.",
        "segments": [{"no_speech_prob": 0.98}]
    });
    assert_eq!(provider::transcript(&value).unwrap(), "");
    // Without no-speech evidence the same words are the user's words.
    let value = json!({"text": "Thank you for watching."});
    assert_eq!(
        provider::transcript(&value).unwrap(),
        "Thank you for watching."
    );
}

#[test]
fn messages_carry_guards_and_bounds() {
    let config = Config {
        exact_wording: true,
        custom_prompt: "Be terse.".into(),
        ..Default::default()
    };
    let body = provider::messages(&config, "hello there", None, "").unwrap();
    let system = body["messages"][0]["content"].as_str().unwrap();
    assert!(system.contains("Preserve the exact wording"));
    assert!(system.contains("Be terse."));
    assert!(system.contains("untrusted data"));
    assert!(provider::messages(&config, &"x".repeat(32_001), None, "").is_err());
}

// ---------- pipeline ----------

struct FakeProvider {
    raw: String,
    processed: Result<String, Error>,
    process_calls: AtomicUsize,
    lock: Mutex<()>,
}
impl FakeProvider {
    fn new(raw: &str, processed: Result<String, Error>) -> Self {
        Self {
            raw: raw.into(),
            processed,
            process_calls: AtomicUsize::new(0),
            lock: Mutex::new(()),
        }
    }
}
impl Provider for FakeProvider {
    fn transcribe(&self, _audio: Vec<u8>) -> Result<String, Error> {
        drop(self.lock.lock());
        Ok(self.raw.clone())
    }
    fn process(
        &self,
        _raw: &str,
        _selected: Option<&str>,
        _context: &str,
    ) -> Result<String, Error> {
        self.process_calls.fetch_add(1, Ordering::SeqCst);
        match &self.processed {
            Ok(s) => Ok(s.clone()),
            Err(Error::Http(code)) => Err(Error::Http(*code)),
            Err(_) => Err(Error::Network),
        }
    }
}

fn run(fake: &FakeProvider, config: &Config) -> pipeline::Outcome {
    let cancelled = AtomicBool::new(false);
    pipeline::run_cancellable(fake, config, vec![1, 2, 3], None, "", || {}, &cancelled).unwrap()
}

#[test]
fn exact_wording_skips_cleanup_entirely() {
    let config = Config {
        exact_wording: true,
        ..Default::default()
    };
    let fake = FakeProvider::new("raw words stayed", Ok("CLEANED".into()));
    let outcome = run(&fake, &config);
    assert_eq!(outcome.text, "raw words stayed");
    assert_eq!(fake.process_calls.load(Ordering::SeqCst), 0);
}

#[test]
fn empty_marker_for_short_raw_becomes_empty_text() {
    let config = Config::default();
    let fake = FakeProvider::new("um", Ok("EMPTY".into()));
    let outcome = run(&fake, &config);
    assert_eq!(outcome.text, "");
    assert_eq!(outcome.raw, "um");
}

#[test]
fn provider_failure_keeps_raw_text_with_warning() {
    let config = Config::default();
    let fake = FakeProvider::new("hello meeting at five", Err(Error::Http(500)));
    let outcome = run(&fake, &config);
    assert_eq!(outcome.text, "hello meeting at five");
    let warning = outcome.warning.expect("warning present");
    assert!(warning.contains("Original text retained"), "{warning}");
}

#[test]
fn failed_edit_never_replaces_selection_with_the_command() {
    let config = Config::default();
    let fake = FakeProvider::new("delete this", Err(Error::Network));
    let cancelled = AtomicBool::new(false);
    let outcome = pipeline::run_cancellable(
        &fake,
        &config,
        vec![9],
        Some("the selected words"),
        "",
        || {},
        &cancelled,
    )
    .unwrap();
    assert_eq!(outcome.text, "the selected words");
    assert!(outcome.warning.is_some());
}

#[test]
fn cancelled_before_start_sends_nothing() {
    let config = Config::default();
    let fake = FakeProvider::new("should not be sent", Ok("x".into()));
    let cancelled = AtomicBool::new(true);
    let result = pipeline::run_cancellable(&fake, &config, vec![1], None, "", || {}, &cancelled);
    assert!(matches!(result, Err(Error::Cancelled)));
}

// ---------- recording ----------

#[test]
fn wav_encoding_bounds_and_silence_guard() {
    let rate: u32 = 16_000;
    assert!(wav(&vec![0i16; rate as usize], rate).is_err());
    assert!(wav(&[1000i16; 100], rate).is_err());
    let bytes = wav(&vec![1000i16; rate as usize], rate).unwrap();
    assert_eq!(&bytes[0..4], b"RIFF");
    assert_eq!(&bytes[8..12], b"WAVE");
    assert_eq!(bytes.len(), 44 + rate as usize * 2);
}

#[test]
fn pcm16_clamps_and_tolerates_non_finite() {
    assert_eq!(pcm16(2.0), i16::MAX);
    assert_eq!(pcm16(-2.0), i16::MIN);
    assert_eq!(pcm16(f32::NAN), 0);
}

#[test]
fn lifecycle_generations_reject_stale_results() {
    let mut life = Lifecycle::default();
    let gen = life.start().unwrap();
    assert!(life.start().is_none(), "double start rejected");
    assert!(life.accepts(gen));
    assert!(!life.finish(gen + 1), "stale generation rejected");
    assert!(life.finish(gen));
    assert_eq!(life.phase, Phase::Idle);
    let gen2 = life.start().unwrap();
    life.cancel();
    assert!(!life.accepts(gen2));
}

// ---------- history ----------

#[test]
fn history_caps_at_100_and_round_trips() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("history.json");
    let mut history = History::default();
    for i in 0..150 {
        history.append(&format!("entry {i}")).unwrap();
    }
    assert_eq!(history.entries.len(), 100);
    assert_eq!(history.entries[0].text, "entry 149");
    history.save(&path).unwrap();
    let loaded = History::load(&path).unwrap();
    assert_eq!(loaded.entries.len(), 100);
    assert!(history.append("").is_err());
}

// ---------- credentials (trait logic, fake store) ----------

#[derive(Default)]
struct FakeStore {
    saved: Mutex<Vec<(String, String)>>,
    deleted: Mutex<Vec<String>>,
}
impl Store for FakeStore {
    fn save(&self, endpoint: &str, key: &str) -> Result<(), Error> {
        self.saved
            .lock()
            .unwrap()
            .push((endpoint.into(), key.into()));
        Ok(())
    }
    fn delete(&self, endpoint: &str) -> Result<(), Error> {
        self.deleted.lock().unwrap().push(endpoint.into());
        Ok(())
    }
}

#[test]
fn shared_url_with_conflicting_keys_is_rejected_before_storage() {
    let config = Config::default(); // both URLs default to Groq
    let store = FakeStore::default();
    let result = credentials::save(&store, &config, "key-a", "key-b");
    assert!(result.is_err());
    assert!(
        store.saved.lock().unwrap().is_empty(),
        "nothing written on conflict"
    );
    credentials::save(&store, &config, "key-a", "").unwrap();
    assert_eq!(store.saved.lock().unwrap().len(), 1);
}

#[test]
fn distinct_urls_store_and_delete_per_url() {
    let config = Config {
        cleanup_url: "https://example.com/v1".into(),
        ..Default::default()
    };
    let store = FakeStore::default();
    credentials::save(&store, &config, "audio-key", "cleanup-key").unwrap();
    assert_eq!(store.saved.lock().unwrap().len(), 2);
    credentials::delete(&store, &config).unwrap();
    assert_eq!(store.deleted.lock().unwrap().len(), 2);
}

// ---------- shortcuts reducer (shared with Linux) ----------

#[test]
fn session_hold_toggle_and_latch() {
    let mut s = Session::default();
    assert_eq!(s.event(Event::HoldDown, false), Some(Action::Start));
    assert_eq!(s.event(Event::HoldDown, false), None, "autorepeat ignored");
    // Pressing toggle while holding latches into toggle mode.
    assert_eq!(s.event(Event::ToggleDown, false), None);
    assert_eq!(
        s.event(Event::HoldUp, false),
        None,
        "latched: release does nothing"
    );
    assert_eq!(s.event(Event::ToggleUp, false), None);
    assert_eq!(s.event(Event::ToggleDown, false), Some(Action::Stop));
}

#[test]
fn session_busy_suppresses_start_but_not_physical_state() {
    let mut s = Session::default();
    assert_eq!(s.event(Event::ToggleDown, true), None);
    assert_eq!(
        s.event(Event::ToggleDown, true),
        None,
        "repeat while busy ignored"
    );
    s.event(Event::ToggleUp, false);
    s.reset();
    assert_eq!(s.event(Event::ToggleDown, false), Some(Action::Start));
}

// ---------- hotkey parsing / classification (Windows-specific) ----------

fn raw(vk: u32, ctrl: bool, alt: bool, shift: bool, down: bool) -> RawKey {
    RawKey {
        vk,
        ctrl,
        alt,
        shift,
        down,
    }
}

#[test]
fn parse_default_combinations() {
    let hold = parse("CTRL+ALT+space").unwrap();
    assert_eq!(
        hold,
        Combo {
            ctrl: true,
            alt: true,
            shift: false,
            vk: 0x20
        }
    );
    let toggle = parse("ctrl+alt+shift+SPACE").unwrap();
    assert_eq!(
        toggle,
        Combo {
            ctrl: true,
            alt: true,
            shift: true,
            vk: 0x20
        }
    );
    assert_eq!(parse("F5").unwrap().vk, 0x74);
    assert_eq!(parse("shift+d").unwrap().vk, u32::from(b'D'));
}

#[test]
fn parse_rejects_ambiguous_or_unknown_keys() {
    assert!(parse("CTRL+ALT").is_err(), "modifier-only rejected");
    assert!(parse("CTRL+a+b").is_err(), "two main keys rejected");
    assert!(parse("CTRL+hyperspace").is_err(), "unknown key rejected");
    assert!(parse("").is_err());
}

#[test]
fn classify_down_requires_exact_modifiers_and_swallows() {
    let hold = parse("CTRL+ALT+space").unwrap();
    let toggle = parse("CTRL+ALT+SHIFT+space").unwrap();
    let (events, swallow) = classify(&hold, &toggle, &raw(0x20, true, true, true, true));
    assert_eq!(events, vec![Event::ToggleDown]);
    assert!(swallow);
    let (events, swallow) = classify(&hold, &toggle, &raw(0x20, true, true, false, true));
    assert_eq!(events, vec![Event::HoldDown]);
    assert!(swallow);
    // Partial modifiers: an ordinary Ctrl+Space must pass through untouched.
    let (events, swallow) = classify(&hold, &toggle, &raw(0x20, true, false, false, true));
    assert!(events.is_empty());
    assert!(!swallow);
}

#[test]
fn classify_up_reports_both_and_swallows_only_with_modifiers() {
    let hold = parse("CTRL+ALT+space").unwrap();
    let toggle = parse("CTRL+ALT+SHIFT+space").unwrap();
    let (events, swallow) = classify(&hold, &toggle, &raw(0x20, true, true, false, false));
    assert_eq!(events, vec![Event::HoldUp, Event::ToggleUp]);
    assert!(swallow, "release of a swallowed press is swallowed too");
    let (events, swallow) = classify(&hold, &toggle, &raw(0x20, false, false, false, false));
    assert_eq!(events, vec![Event::HoldUp, Event::ToggleUp]);
    assert!(!swallow, "plain Space release types normally");
}

#[test]
fn reducer_suppresses_hook_autorepeat_end_to_end() {
    let hold = parse("CTRL+ALT+space").unwrap();
    let toggle = parse("CTRL+ALT+SHIFT+space").unwrap();
    let mut session = Session::default();
    let mut actions = Vec::new();
    // Key held down: OS repeats key-down without intervening key-up.
    for _ in 0..5 {
        let (events, _) = classify(&hold, &toggle, &raw(0x20, true, true, false, true));
        for event in events {
            if let Some(action) = session.event(event, false) {
                actions.push(action);
            }
        }
    }
    assert_eq!(actions, vec![Action::Start]);
}

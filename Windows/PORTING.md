# One Notype on Windows, Mac and Linux

Notype has three clients: Swift on Mac (`Sources/`), Rust on Linux (`linux/`) and Python on Windows (`Windows/`). They should feel like
one app. This page is the trail for bringing the newest Windows features to the other two. From the repository folder, on any system
with Python 3.11 or newer, run:

```sh
python3 Windows/port.py
```

It needs nothing installed. It checks the shared rules on your computer and prints the map below.

## How to port a feature

1. Find it in the map. Read the Windows file: it is the reference for behavior.
2. Load `Windows/shared_rules.json` in a test of your client. It holds every prompt, and inputs with the exact answers expected.
   A rule that passes there behaves the same everywhere.
3. Build the part your system must provide. Keep the setting's name, default and stored form from the table further down.
4. Mac: `make check`. Linux, from `linux/`: `cargo test --locked`. Test microphones, shortcuts and typing by hand, on real hardware.

Changing a rule for everyone? Change the Windows module, run `python3 Windows/port.py --write`, and commit the new file with it.

<!-- map -->
## The map

"Start at" is the nearest existing file in that client.

| Feature | Windows reference | The system must provide | Mac: start at | Linux: start at |
| --- | --- | --- | --- | --- |
| G1 Retry a failed dictation | `app.py` `keep`, `retry_waiting` | Audio held in memory | `AppState.swift` | `recording.rs`, `pipeline.rs` |
| G2 Keep partial audio | `audio.py` `Capture` | Signs of a lost or stuck microphone | `AudioRecorder.swift` | `audio.rs`, `capture.rs` |
| G3 Esc to cancel | `windows_input.py` `EscapeKey` | A global Esc key, held only while dictating | `HotkeyManager.swift` | `shortcuts.rs` |
| G4 Ranked microphones | `audio.py` `find`, `preferred` | Stable microphone names | `AudioRecorder.swift` | `audio.rs` |
| G5 Silent microphone warning | `audio.py` `Capture.silent` | Sound level | `RecordingOverlay.swift` | `ui.rs` |
| G6 20 minutes, sent in parts | `ahead.py` `split` | Nothing | `TranscriptionService.swift` | `recording.rs`, `provider.rs` |
| G7 Backup speech service | `pipeline.py` `speech_to_text` | A safe place for one more key | `TranscriptionService.swift` | `provider.rs`, `credentials.rs` |
| G8 Undo the cleanup | `context.py` `select_text` | Read, select and replace text in the focused field | `AppTextInsertionCore.swift` | `insertion.rs` |
| G9 Cleanup strength | `prompts.py`, `transcript.py` | Nothing | `PostProcessingService.swift` | `pipeline.rs` |
| G10 Style per app | `routing.py` `place` | The app's name and window title | `AppContextService.swift` | `pipeline.rs` |
| G11 Prompts to AI apps | `transcript.py` `drops_details` | Same as G10 | `PostProcessingService.swift` | `pipeline.rs` |
| G12 Saved rewrites | `app.py` `rewrite`, `lists.py` `Changes` | Selected text, more shortcuts | `AppState.swift` | `shortcuts.rs`, `insertion.rs` |
| G13 Words and snippets | `lists.py`, `routing.py` `hold_snippets` | Nothing | `SettingsView.swift` | `config.rs`, `ui.rs` |
| G14 Several languages | `languages.py` | Nothing | `TranscriptionService.swift` | `provider.rs` |
| Written while you talk | `ahead.py`, `drafting.py` | Nothing | `AppState.swift` | `pipeline.rs` |
| Live words | `live.py`, `overlay.py` `live` | Sound while it is recorded; a place to show two lines | `RealtimeTranscriptionService.swift`, `RecordingOverlay.swift` | `provider.rs`, `ui.rs` |
| Stronger prompts for AI apps | `prompts.py` `STRONG_PROMPT`, `transcript.py` `weakens_prompt` | Same as G10 | `PostProcessingService.swift` | `pipeline.rs` |
| Notes for calls and conversations | `meetings.py`, `notes.py` | Sound of the microphone and of what the computer plays, as 16 kHz mono; a place to keep encrypted files | `AudioRecorder.swift` (ScreenCaptureKit for the played sound) | `audio.rs` (a PipeWire monitor source) |
| Noticing a call | `calls.py` `calling`, `Watch` | Which programs use the microphone, and browser titles | `AppContextService.swift` | `audio.rs` |
| Calendar and reminders | `agenda.py` | A safe place for one more secret; a pop-up | `AppState.swift` | `credentials.rs`, `ui.rs` |
| Media goes to 5% while dictating | `media.py` `lower`, `restore` | The volume of each program that plays sound, and which use the microphone | `AudioRecorder.swift` | `audio.rs` |
| Sounds | `sounds.py` | Playing 16-bit sound at once: open the speakers ahead of time (`endpoints.Speaker`) | `AudioRecorder.swift` | `audio.rs` |
| G15 File names in editors | `filenames.py`, `context.py` `visible_files` | Names of tabs and list rows on screen | `AppContextService.swift` | `insertion.rs` |

App names in `routing.py` are Windows process names. On Mac use bundle names, on Linux desktop file names, and keep the six groups.
<!-- map -->

## Settings that must mean the same everywhere

| Name | Default | Stored as |
| --- | --- | --- |
| `cleanup_level` | `Light` | `None`, `Light`, `Medium` or `High` |
| `languages` | empty | Codes, most important first: `en, hi`. Empty means any |
| `vocabulary` | empty | One entry per line: `Word`, or `heard => Word` |
| `macros` | empty | One snippet per line: `words you say => text`. `\n` is a line break; `\\n` is the characters themselves |
| `styles` | empty | Group to `Formal`, `Relaxed`, `Very relaxed` or the user's own words |
| `place_levels` | empty | Group to a cleanup strength |
| `app_groups` | empty | App name, or words in a tab's title, to `work`, `personal`, `email`, `code`, `ai` or `other` |
| `rewrites` | three | List of `name`, `instruction`, `shortcut` |
| `microphone` | `Default` | Preferred microphones, one per line, best first |
| `backup_url`, `backup_model` | off | The backup key is stored separately, never in this file |
| `cloudflare_account` | empty | 32 letters and digits. The Cloudflare token and the Google key are stored separately. `overflow.py` has the addresses, models and order |
| `max_minutes` | `20` | Whole minutes |
| `strong_prompts` | on | `true` or `false` |
| `detect_calls` | on | `true` or `false`. It only offers notes, and never starts them |
| `calls_ignored` | empty | Names of calling apps, separated by commas |
| `remind_minutes` | `30` | 0 to 120. 0 is never |
| `calendar` | empty | `link` or `google`. The private link, or Google's sign-in, is stored with the keys, never in this file |

The Mac app keeps its snippets as a list of `command` and `payload`. Convert at the edge; the rules are the same.
History, saved audio and nearby text stay **off** by default on every system, with no account and no tracking.

## What has been checked

The Windows app was built and tested on Windows only. Nobody has run `port.py` on a Mac or on Linux yet, and none of the features above has been
ported from here. If you do either, please update this section.

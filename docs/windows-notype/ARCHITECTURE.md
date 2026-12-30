# Windows architecture

Baseline: `main` of nishant-Tiwari24/notype (macOS Swift app + Rust Linux
port in `linux/`). This port adds an isolated `windows-notype/` crate; no macOS or
Linux code changes besides a README pointer, a CHANGELOG entry, docs and the
CI workflow. Upstream identity and the MIT license are retained.

## Component mapping

| macOS / Linux component | Windows disposition |
| --- | --- |
| AppState pipeline orchestration | `src/app.rs` orchestrates; `pipeline.rs` is the shared provider-independent core, copied from `linux/`. |
| AudioRecorder (CoreAudio / CPAL-ALSA) | `src/audio.rs` is the Linux CPAL recorder verbatim; on Windows CPAL uses WASAPI. Same bounded mono PCM16 + in-memory WAV contract. |
| TranscriptionService / PostProcessingService | `src/provider.rs` + `resources/cleanup.txt`/`edit.txt`, copied from `linux/` (prompts verbatim, one-model processing, raw fallback). |
| ShortcutCore Session reducer | `src/shortcuts.rs`, copied from `linux/` and reused unchanged. |
| Shortcut parsing/delivery | New pure `src/hotkey.rs` (parse `CTRL+ALT+space` style text -> VK + modifiers; classify raw key events) plus `src/kbdhook.rs`: a `WH_KEYBOARD_LL_HOOK` on a dedicated thread with its own message pump. Windows has no portal broker and `RegisterHotKey` has no key-release event, so a low-level hook is the documented mechanism for hold-to-talk. The hook is explicit-opt-in, swallows only the two configured combinations, and forwards everything else via `CallNextHookEx`. |
| KeychainStorage (macOS) / Secret Service (Linux) | `src/security.rs`: Windows Credential Manager generic credentials (`CredWriteW`/`CredReadW`/`CredDeleteW`, target `so.notype.windows/<endpoint>`), explicitly scoped per provider URL with no plaintext fallback — the same rule as both existing ports. |
| AppTextInsertion (AT-SPI on Linux) | `src/insertion.rs`: clipboard + `SendInput` Ctrl+V with save/set/restore-if-unchanged (default on). There is no cross-app verified field write on Windows, so this only runs when another app has focus (Notype may be open in the background or hidden; skipped when Notype itself is focused), is never retried, and falls back to explicit Copy. |
| Menu bar / StatusNotifier tray | `src/tray.rs` on `tray-icon`/`muda`: Open, Start-stop, Cancel, Quit; tooltip mirrors recording/processing state. |
| SettingsView / SetupView (SwiftUI) / GTK window | `src/app.rs` + `src/main.rs`: a single egui (eframe/glow) window with provider model/key fields, microphone selection, record/cancel/copy/paste, Edit Mode source, optional spelling context, and the same opt-in flags (`exact_wording`, `save_history`, `automatic_insertion`, `run_in_background`, `recording_popup`). |
| PipelineHistoryStore | `src/history.rs` copied from `linux/` (opt-in, final-text only, 100 entries). |
| config / APIConfigurationDraft | `src/config.rs`: same schema/defaults/Limits as `linux/`; paths resolve to `%APPDATA%\notype` (`%LOCALAPPDATA%`, then `%USERPROFILE%\AppData\Roaming` fallbacks) and the Unix-only directory-mode check is compiled out on Windows. |
| UpdateManager | Not ported. No update polling/network beacons; distribution is by the CI artifact / packaging scripts until a maintainer designs an updater. |
| Typewriter, Bluetooth warmup, voice routing, realtime streaming | Not ported in v1 (same as Linux v1). |

## Boundaries and threading

Rust owns settings, provider transport, state and audio; eframe owns the
window; the OS owns capture (WASAPI via CPAL), the hook, the clipboard and
the credential vault. The Win32 surfaces (hook, `SendInput`, Credential
Manager) are small hand-declared FFI blocks against `user32`/`advapi32`
instead of a generated-bindings crate, so their ABI is reviewable in one
place and cannot drift with binding-crate versions. Each has a
`cfg(not(windows))` stub; the portable core builds and tests with
`--no-default-features` anywhere, mirroring `linux/`.

Thread discipline mirrors the Linux port's GTK rule: the UI thread alone
touches widgets. The hook thread only classifies keys and queues
`shortcuts::Event`s. Stopping capture and WAV encoding happens on the UI
thread (in-memory, bounded); credential loads and the blocking provider
pipeline run on a worker thread that reports through an mpsc channel;
`Lifecycle` generations reject stale completions after Cancel. The UI polls
tray/hook/worker queues each frame (120 ms repaint) rather than waking the
window from foreign threads.

Provider contract is unchanged from Linux/macOS: HTTPS only (HTTP loopback
allowed for local models), keys bound to the exact base URL, finite
timeouts, no redirects, bounded responses, no automatic retries of
billable POSTs, and conservative cleanup guards (`pipeline::suspicious`)
that retain raw text on failure. Failed Edit Mode never turns the spoken
command into replacement text.

## Known platform specifics

- Windows keyboards emit no `Fn` key event (Fn is handled inside the
  keyboard and never reaches Windows), so the defaults are hold =
  `Ctrl+Alt+Space` and toggle = `Ctrl+Space` (tap once to start, tap again
  to stop; same text format as Linux is stored, parsed by `hotkey.rs`).
  Older settings that still contain the old `Ctrl+Alt+SHIFT+space` toggle
  default are moved to `Ctrl+Space` on load; custom values are kept.
  Custom combinations can be edited in the Audio & shortcuts fields today.
- Low-level hooks do not fire on the secure desktop (UAC prompts, lock
  screen) and are silently lifted by Windows if the callback exceeds its
  time budget; our callback only classifies and queues, and the UI reports
  hook-thread exit only through the Enable toggle state. Elevated target
  apps cannot receive `SendInput` from a non-elevated Notype (UIPI) —
  automatic paste then fails safe to the retained result + Copy.
- Credential Manager generic credentials are per-user; `CRED_PERSIST_LOCAL_MACHINE`
  keeps them for the user profile without roaming secrets to other machines.

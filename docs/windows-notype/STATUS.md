# Windows status and release blockers

Status: **development implementation, not a production release candidate.**
Code-complete for the v1 scope below; not yet verified on physical Windows
hardware. Automated core tests and the CI release build must pass before
merge, and the manual checks in TESTING.md must be run by a maintainer (or
documented as pending in a draft PR, per AGENTS.md).

## Implemented (code exists)

- Portable core ported from `linux/`: config validation/bounds, Groq and
  OpenAI-compatible transcription + cleanup (`Provider` seam), pipeline
  guards (exact wording, EMPTY handling, suspicious-output fallback,
  Edit-Mode failure retention), recording lifecycle/generations, WAV
  encoding bounds, opt-in final-text history, URL-scoped credential rules,
  and the hold/toggle `Session` reducer.
- New pure hotkey module: parses the stored shortcut text, classifies raw
  key events (exact-modifier key-down, positional key-up, swallow rules),
  unit-tested including end-to-end autorepeat suppression through `Session`.
- WASAPI capture via the Linux CPAL recorder (device enumeration by name,
  default-device selection, 120 s bound, stall watchdog, failure flag).
- Global shortcuts via an explicit-opt-in `WH_KEYBOARD_LL_HOOK` thread.
- Credentials in Windows Credential Manager only; no plaintext fallback.
- Tray icon + menu (Open / Start-stop / Cancel / Quit), close-to-tray.
- Always-on-top recording overlay window (top center of the screen, borderless,
  no taskbar entry, does not take focus): recording dot + timer, progress text,
  Cancel button, and a result message with a Close button that stays open
  after text is pasted (automatic or by hotkey) until dismissed. Controlled
  by `recording_popup`.
- Default toggle shortcut is `Ctrl+Space` (tap to start, tap again to stop);
  old `Ctrl+Alt+SHIFT+space` values in saved settings migrate on load.
- The UI repaints only while recording/working; hotkeys, tray clicks and
  worker results wake it directly instead of a constant repaint timer.
- Live dictation (on by default): while a recording runs, the audio is cut
  at pauses (1.2–7 s chunks, transcription only) and each chunk is pasted
  at the cursor, so one toggle starts it and the text arrives without a
  second press; the next toggle stops it. Uses one transcription request
  per pause. Edit Mode keeps the single-result flow.
- Guided "Getting started" checklist card; on-screen shortcut recorder
  buttons for hold and toggle; history list with per-entry Copy / Retry /
  Delete and export to a text file; Bluetooth / Hands-Free inputs get a
  400 ms warm-up before capture.
- Typewriter reveal in the Result box: new text types out at 0.03 s per
  character with a blinking type guide while the paste already went out.
- Typewriter page window (button or tray): paper tone and ink colour cycle,
  text types out in Special Elite, Copy/Clear/Close buttons. Synthesized key
  clicks and a bell on line breaks (checkbox, default on).
- Automatic paste (`SendInput` Ctrl+V) into whichever app has focus when
  dictation ends (default on; skipped when Notype itself is focused; window
  open in the background or hidden), with previous-clipboard
  restore-if-unchanged and no retries.
- Microphone selection is refreshed on every recording start: the saved
  device is used when present, otherwise the current default input.
- egui window: provider/models/keys, language/timeout/custom prompt/
  vocabulary, microphone refresh/select, Edit Mode source + spelling
  context text boxes, general opt-in flags, corrupt-settings preservation
  (Save disabled until reset/fix), Delete-keys.
- `windows-check` CI on `windows-latest`: fmt, core tests, core clippy,
  release build, packaged `.exe` artifact. No signing/release secrets.

## Verified so far (development environment)

- Pure modules (`hotkey`, `shortcuts`, `recording`) compiled with `rustc`
  and executed: parse/classify/reducer/WAV/lifecycle assertions passed,
  including a real bug found and fixed (lowercase letter keys in shortcut
  text). This ran in a browser WASI harness from the actual source files.
- All crate sources pass `rustfmt` (syntax + formatting).
- `cargo test --no-default-features` and the desktop build could **not** be
  executed in the development browser environment (no Windows target, and
  the browser Cargo dependency acquisition failed on a crates.io tarball);
  they are the `windows-check` CI job's job on `windows-latest`.

## Release blockers (manual verification pending)

1. First `windows-check` CI run green (core tests, clippy, release build),
   including egui/tray-icon/muda API compatibility at the pinned versions.
2. Microphone: default + named device capture, format conversion, 120 s
   cap, unplug/stall behaviour, Windows mic-privacy denial path.
3. Hook: hold and toggle delivery across foreground apps, autorepeat,
   modifier-release ordering, conflicts with apps that own
   Ctrl+Alt+Space, non-delivery on secure desktop documented in-app/onboarding.
4. Credential Manager: save/load/delete per URL, shared-URL rule, vault
   unavailable/locked errors, no key material in logs/settings.
5. Insertion: paste into representative targets (Notepad, browser fields,
   chat apps), clipboard restore correctness, UIPI/elevated-target failure
   path, password fields (paste still possible — user must be aware;
   consider a future password-field guard via UI Automation).
6. Tray: icon/menu behaviour, reopen/quit, DPI scaling, explorer restart
   (icon re-registration).
7. Provider smoke test with a maintainer-owned test key (never committed):
   Groq defaults end-to-end, plus one local/OpenAI-compatible endpoint;
   401/429/timeout surfaces raw-fallback behaviour.
8. Installer: `packaging/notype-windows.iss` (Inno) clean install/remove
   on a stock Windows 11 VM; SmartScreen/unsigned-binary expectation set.
9. `Cargo.lock`: commit the lockfile generated by the first CI/local build
   and switch CI to `--locked` (Linux keeps a committed lock).

## Explicitly not in v1

Realtime streaming transcription, double-tap-to-lock, sided modifiers,
per-shortcut cleanup overrides, original-field (cross-window) insertion,
selected-text capture from other apps, context screenshots/inference,
waveform animation in the overlay, login autostart, auto-update, code signing.

# Windows testing

## Automated

`windows-notype/tests/core.rs` (synthetic fixtures only, no live provider, mic,
clipboard, vault or hook):

- config defaults, endpoint rules (HTTPS/loopback), save/load round-trip,
  corrupt-file rejection;
- provider helpers: response formats, stock-phrase/no-speech suppression,
  message bounds and exact-wording/custom-prompt guards;
- pipeline with a fake `Provider`: exact-wording skip, `EMPTY` handling,
  provider-failure raw retention, Edit-Mode failure never replacing the
  selection with the spoken command, cancellation before any request;
- recording: WAV header/bounds/silence guard, PCM clamping, lifecycle
  generation rejection of stale completions;
- history: 100-entry cap, round-trip, empty rejection;
- credentials trait logic with a fake store: shared-URL conflicting keys
  rejected before any write, per-URL save/delete counts;
- `Session` reducer: hold/toggle/latch, busy suppression, autorepeat;
- hotkey: parsing (defaults, F-keys, letters, malformed input),
  classification exactness and swallow rules, end-to-end autorepeat
  suppression through the reducer.

Run:

```powershell
cargo test --no-default-features   # portable core, anywhere
cargo test                         # + desktop build on Windows
cargo fmt --check
cargo clippy --no-default-features --all-targets -- -D warnings
```

CI (`.github/workflows/windows-check.yml`, `windows-latest`) runs fmt,
core tests + clippy, and a release build, uploading the packaged `.exe`.

### Evidence from the development environment

The port was authored in a browser environment with no Windows target:
the pure modules (`hotkey.rs`, `shortcuts.rs`, `recording.rs` — the exact
source files) were compiled with `rustc` and executed under a WASI
harness; all assertions above for those modules passed, after fixing one
real bug the harness caught (lowercase letter keys in shortcut text were
rejected). Every crate source passes `rustfmt`. The full
`cargo test`/desktop build was not runnable there (no Windows toolchain;
browser Cargo dependency acquisition failed on a crates.io tarball,
reported separately) — that is precisely what the `windows-latest` CI job
covers, and its first run is a merge gate.

## Manual verification (maintainer, before release)

Per AGENTS.md these flows cannot be certified by unit tests. Use a
throwaway provider key; never commit keys, audio or transcripts.

1. **Mic:** default device dictation; named device after Refresh;
   permission denied path; device unplugged mid-recording; 120 s cap;
   stall watchdog message.
2. **Hook:** hold-to-talk and toggle in Notepad, a browser field and a
   chat app; key autorepeat while holding; releasing Shift before Space
   on toggle-off; combination owned by another app (graceful no-op);
   hook off ⇒ no recording from keyboard.
3. **Credentials:** save keys for shared and distinct URLs; restart app
   and dictate; change URL and confirm old key is not sent (401 expected);
   Delete keys; vault unavailable error text (no fallback file created).
4. **Insertion:** enable automatic paste, hide window, dictate into
   Notepad/browser/chat; previous clipboard restored; clipboard changed
   by the user mid-paste is not clobbered; elevated target fails safe to
   Copy. Paste into a password field only with eyes open (known v1 gap).
5. **Tray/window:** close hides to tray; double-click toggles; menu
   Cancel/Quit; Explorer restart icon; 150% DPI layout.
6. **Provider smoke:** Groq defaults end-to-end; one local
   OpenAI-compatible endpoint over loopback HTTP; 401/429/timeout each
   surface raw text with a warning and insert nothing automatically.
7. **Settings safety:** corrupt `config.json` is preserved with Save
   disabled until Reset/fix; history off leaves no `history.json` writes.

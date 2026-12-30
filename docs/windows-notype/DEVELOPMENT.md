# Windows development

Use a current stable Rust toolchain (MSVC host). From `windows-notype/:

```powershell
cargo build
cargo run
cargo fmt --check
cargo clippy --locked --all-targets -- -D warnings
cargo test --locked
cargo test --locked --no-default-features   # portable core only
cargo build --locked --release
```

There is no committed `Cargo.lock` yet: the first local/CI build generates
one — commit it and switch the commands above (and CI) to `--locked`,
mirroring `linux/`. Until then drop `--locked`.

`--no-default-features` builds the portable core (config, provider,
pipeline, recording, history, credentials trait logic, shortcut reducer,
hotkey parser/classifier) with no Win32/egui/audio dependencies and its
tests run anywhere. The `desktop` feature (default) adds CPAL/WASAPI,
eframe/egui, arboard, tray-icon/muda and the hand-written Win32 FFI modules
(`kbdhook`, `insertion`, `security`), each with a `cfg(not(windows))` stub
so non-Windows type-checking of the portable surface stays possible.

The `windows-check` workflow (`.github/workflows/windows-check.yml`) runs
fmt, core tests, core clippy and a release build on `windows-latest` and
uploads the packaged `.exe`. It has no secrets and publishes nothing. Do
not add signing credentials or release publishing to it without maintainer
approval (see AGENTS.md — workflow changes are high risk).

The root `make check` remains macOS-only (Swift type-check + tests). Run
it on a Mac before merge; run `git diff --check` everywhere.

## Conventions inherited from the Linux port

- Synthetic fixtures only in tests. Never commit real audio, transcripts,
  screenshots, clipboard contents, API keys or provider URLs with secrets.
- No telemetry, logging of user content, or new network endpoints without
  explicit maintainer approval. Error strings must never contain keys,
  transcripts or audio.
- Credential/clipboard/hook/insertion changes are high risk (AGENTS.md):
  call them out in the PR with manual verification steps.
- Keep the FFI surface minimal and in its dedicated module
  (`kbdhook.rs`, `insertion.rs`, `security.rs`). New Win32 calls belong in
  those files with the same stub pattern, not scattered through the UI.

## Troubleshooting

- **Mic silent/empty result:** Refresh microphones, check Windows Sound
  settings default input, and mic privacy permission. A saved device name
  that no longer exists now falls back to the current default input at the
  next recording start.
- **Shortcut does nothing:** enable **Enable global shortcuts** explicitly
  (nothing registers at startup). Check another app doesn't own
  `Ctrl+Space` or `Ctrl+Alt+Space` (some IMEs, editors and launchers use
  them). Windows keyboards have no `Fn` key event, so `Fn+Space` cannot be
  bound; `Ctrl+Space` is the default toggle. Hooks don't fire on the secure
  desktop (lock screen/UAC) by OS design.
- **Paste didn't land:** automatic paste requires another app to have focus
  (it is skipped while Notype's window is focused) and the target field to
  stay focused and unchanged; elevated targets reject input from
  non-elevated apps (UIPI). The transcript stays in the result
  box — use Copy. Never retry repeatedly: an unconfirmed paste may have
  partially landed.
- **401/403:** save the key for that exact URL (keys are URL-scoped).
- **429/timeout:** wait and re-dictate manually; there are no hidden retries.
- **Corrupt settings:** the app preserves the file and disables Save until
  you fix it or choose Reset; startup never overwrites it silently.

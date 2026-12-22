# Notype for Windows — development

Native Rust application for Windows 10/11, isolated from the macOS
implementation and mirroring the [Linux port](../linux/README.md). This is a
working development implementation, **not a production release candidate**:
background tray operation, WASAPI recording, global hold/toggle shortcuts and
opt-in paste insertion are implemented, but hardware/provider verification on
real Windows machines is still pending. See
[STATUS](../docs/windows-notype/STATUS.md) for release blockers.

## Build

Prerequisites: a current stable Rust toolchain (`rustup default stable`) and,
on first build, network access to crates.io. No C++ build tools are required
beyond the MSVC targeting pack that ships with Visual Studio Build Tools or
the `rustup` MSVC toolchain host.

From `windows-notype/:

```powershell
cargo build --release
.\target\release\notype-windows.exe
```

Core-only checks (no desktop feature, runs anywhere):

```powershell
cargo test --no-default-features
cargo fmt --check
cargo clippy --no-default-features --all-targets -- -D warnings
```

The `windows-check` GitHub Actions workflow runs the same commands plus a
release build on `windows-latest` and uploads the `.exe` as an artifact.

## First run

1. Open **Provider & models**, confirm the Groq defaults (or your
   OpenAI-compatible base URLs/models), paste your API key(s) and press
   **Save settings**. Keys are stored only in Windows Credential Manager,
   scoped to the exact provider URL; blank key fields keep the saved key,
   and **Delete saved API keys** removes them explicitly. Settings live in
   `%APPDATA%\notype\config.json`.
2. In **Audio & shortcuts**, press **Refresh microphones**, pick an input
   (or leave the default), and save again if you changed it.
3. Press **Record**, speak, then **Stop & transcribe**. Review the result,
   then **Copy result** and paste manually — keep Notype open until pasted.
4. Enable **Enable global shortcuts** to use the keyboard everywhere:
   hold `Ctrl+Alt+Space` to talk and release to stop, or tap `Ctrl+Space`
   to toggle (tap once to start, tap again to stop). Windows keyboards
   have no `Fn` key event, so `Ctrl+Space` is the short toggle default.
   The hook starts only when you enable it and swallows only those two
   combinations.
5. **Live dictation** is on by default: one toggle starts a session, and
   each pause is transcribed and pasted at the cursor while you keep
   speaking. The next toggle stops it. Turn it off in **Audio & shortcuts**
   to get one result at the end instead.
6. **Automatically paste into the focused app** is on by default (like
   Win+H): put the cursor in any text field in any app, use the shortcut,
   and the result is pasted there when dictation ends. It works with the
   Notype window open in the background or hidden, skips the paste when
   Notype has focus, restores your previous clipboard text afterwards if
   nobody else replaced it, and never retries an unconfirmed paste. The
   floating bar at the top of the screen shows the timer, progress and the
   result message; after a paste it stays open until you click **Close**.

Closing the window keeps the app running in the tray by default (uncheck
**Keep running in the tray** in General to make close quit). Left-click the
tray icon to reopen, double-click to toggle dictation, and use the tray
menu for Cancel/Quit. There is no autostart registration.

Edit Mode works the Linux way: paste the text to rewrite into **Edit source
text**, dictate an instruction, and review the result before copying. The
optional context box is spelling reference only — it is sent as untrusted
data, never as instructions, and nothing is screenshotted or read from other
apps.

[Architecture](../docs/windows-notype/ARCHITECTURE.md) ·
[Status and release blockers](../docs/windows-notype/STATUS.md) ·
[Installation](../docs/windows-notype/INSTALLATION.md) ·
[Development](../docs/windows-notype/DEVELOPMENT.md) ·
[Privacy](../docs/windows-notype/PRIVACY.md) ·
[Testing](../docs/windows-notype/TESTING.md) ·
[Feature parity](../docs/windows-notype/FEATURE_PARITY.md)

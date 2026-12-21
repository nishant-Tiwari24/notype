# Notype for Linux — development

Native Rust + GTK4 application, isolated from the macOS implementation. This is an
working development implementation, **not a production release candidate**. Background
operation, native recording banners, a StatusNotifier indicator and opt-in AT-SPI
insertion are implemented. Cross-desktop and Brave compatibility testing is pending.

Build dependencies (Ubuntu/Debian, run yourself if needed):

```sh
sudo apt install build-essential pkg-config libgtk-4-dev libasound2-dev libdbus-1-dev
```

Install a current stable Rust toolchain. Then, from `linux/`:

```sh
cargo build --locked
cargo run --locked
cargo fmt --check
cargo clippy --locked --all-targets -- -D warnings
cargo test --locked
```

Core tests without native development libraries:

```sh
cargo test --locked --no-default-features
```

On first launch open Settings, configure both provider URLs/models and API keys,
then Save. Groq defaults match the macOS app. Matching URLs share a Secret Service
entry. Blank key fields preserve saved credentials; Delete keys explicitly removes
them. For local providers, use an HTTP loopback URL and leave keys blank.

Refresh microphones in Audio & shortcuts. Select the input, save settings, return
to Dictation and press Record, speak, then Stop & transcribe. Review the retained
result and choose Copy, then paste in your destination. Keep Notype open until
pasted (a hidden background window is fine). Clipboard managers can retain copies.

For supported destination applications, enable **Automatically insert into supported
focused text fields** in Settings and Save. Enable global shortcuts, focus the text
field, then dictate using the shortcut. Keep its text, cursor and focus unchanged
until completion. Notype checks the field and verifies the inserted text. Passwords,
selections, fields over 32 KB, unsupported apps and changed targets fall back to a
retained result and explicit Copy. Browser accessibility support varies; Brave is
not yet verified. Do not retry an unconfirmed insertion before checking the target.

Closing the main window keeps the app running by default. Reopen from the launcher
or tray; **Quit** exits and releases capture/shortcuts. The tray needs a compatible
StatusNotifier host (GNOME installations may lack one). Native desktop banners show
recording/progress with Stop and Cancel controls without focusing Notype. Your desktop
controls banner placement/duration and Do Not Disturb may suppress them. These are
notification banners, not a permanently floating waveform overlay. There is no login autostart.

Enable shortcuts explicitly in Audio & shortcuts. A supporting desktop portal
will ask for approval/bindings. Approved shortcuts are shown in the app; denied,
timed-out or disconnected sessions can be retried with Enable. Use the actual
displayed combinations: the desktop may retain older choices instead of your
preferred triggers. GNOME also requires an installed matching desktop entry.
Use the window controls if unavailable. The app
does not register shortcuts, open the microphone or contact providers on startup.

Edit Mode currently uses text **you paste into Notype**, followed by a spoken
editing instruction; the result is reviewed and copied manually. Optional context
is also manually supplied. Opt-in insertion reads the focused field locally for
change detection, never for provider context; it neither saves nor uploads that
field. No screenshots are captured. A live default-microphone frame check and GNOME binding approval have
passed on the development host; physical shortcut delivery remains unverified.
Synthetic Unicode insertion into a separate real GTK application passed on nested
Weston Wayland with a private accessibility bus. This does not certify Brave or GNOME.

[Architecture](../docs/linux/ARCHITECTURE.md) ·
[Status and release blockers](../docs/linux/STATUS.md) ·
[Build/test details](../docs/linux/DEVELOPMENT.md) ·
[Installation](../docs/linux/INSTALLATION.md) ·
[Privacy](../docs/linux/PRIVACY.md)

Wayland reliability checks: `python3 tests/run_ui.py --backend wayland` (Weston),
`python3 tests/run_ui.py --backend x11` (Xvfb), and `python3 tests/run_portal.py`.
These use isolated synthetic environments, not your actual shortcut permissions.
`python3 tests/run_desktop.py` checks insertion/tray protocols.
`python3 tests/run_ui.py --backend wayland --native-insertion` checks a separate GTK
target on private nested Weston (requires Xvfb, xdotool and at-spi2-core for tests only).

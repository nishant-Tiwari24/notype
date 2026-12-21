# Development

Use a current stable Rust toolchain; tested toolchain is recorded in STATUS.md.
`linux/Cargo.lock` is committed for dependency resolution. Native libraries are
system dependencies, not vendored into the application. Rust GTK bindings target
GTK >=4.0; no minimum distribution ABI is claimed until a baseline build is tested.

Ubuntu/Debian prerequisites (commands for the maintainer; not run system-wide):

```sh
sudo apt install build-essential pkg-config libgtk-4-dev libasound2-dev libdbus-1-dev
# Optional isolated UI testing:
sudo apt install xvfb weston dbus-x11
# Optional isolated Secret Service integration test:
sudo apt install gnome-keyring
```

Fedora equivalents: gcc, pkgconf-pkg-config, gtk4-devel, alsa-lib-devel,
dbus-devel. Arch equivalents: base-devel, gtk4, alsa-lib, dbus. These package sets
have not been verified on those distributions. A functioning Secret Service is
required for keys. PipeWire/Pulse audio via ALSA additionally requires the relevant
ALSA plugin (e.g. pipewire-alsa or libasound2-plugins), provided by the distribution.

From `linux/`:

```sh
cargo build --locked
cargo run --locked
cargo fmt --check
cargo clippy --locked --all-targets -- -D warnings
cargo test --locked
cargo build --locked --release
```

No compiler, network or AI credentials are needed at runtime. Core-only tests can
run with `cargo test --locked --no-default-features`. Integration tests bind only
127.0.0.1. If a sandbox denies local sockets, run those tests in an allowed local
execution environment; never replace them with live-provider calls.

The root `make check` still requires macOS/Xcode tools. Run it on a Mac before
merge; Linux cannot validate AppKit/SwiftUI. Run `git diff --check` on both systems.
No Linux CI workflow has been added in this stage, keeping signing-enabled
workflows untouched. A future isolated, unprivileged Linux check job is desirable.

## Local build without system package installation

During initial development, missing Ubuntu development `.deb` packages were
obtained with `apt-get download` into `/tmp/notype-native-deps` and extracted using
`dpkg-deb -x` into `sysroot/`. Only build metadata/headers/linker symlinks are used;
installed runtime libraries provide actual code. Dangling relative linker symlinks
were pointed at matching installed runtime sonames in this temporary directory.
This is a development workaround, not a distribution or reproducible baseline SDK.

```sh
export PKG_CONFIG_PATH=/tmp/notype-native-deps/sysroot/usr/lib/x86_64-linux-gnu/pkgconfig:/tmp/notype-native-deps/sysroot/usr/share/pkgconfig
export LIBRARY_PATH=/tmp/notype-native-deps/sysroot/usr/lib/x86_64-linux-gnu
cargo build --locked
```

Do not copy this temporary prefix into Cargo config, packages or user machines.
Use normal distro dev packages for release builders.

## Troubleshooting

Automatic insertion is opt-in in Settings. Focus the target after enabling it, then
use the global shortcut; the Record button focuses Notype and therefore uses manual
Copy. Keep focus/text/caret unchanged. AT-SPI (`at-spi2-core`) and a cooperating
application are required. Brave and sandboxed browser fields need separate validation;
no system accessibility setting is changed automatically. Closing hides the window
by default; reopen from the launcher, or use Quit to exit. Native recording banners
obey desktop notification settings. No compatible indicator is required for reopening.

- Missing `gtk4.pc`, `alsa.pc`, `dbus-1.pc`: install development packages, not only runtime libraries.
- Microphone absent: Refresh microphones; check desktop input routing and ALSA plugins. A saved device name is not automatically replaced with a different microphone.
- Secret Service error: unlock/start the desktop's keyring service. There is no plaintext fallback.
- HTTP 400/404: verify base URL and model ID. Base URL ends before `/audio/transcriptions` or `/chat/completions`.
- HTTP 401/403: save the key for that exact URL. Changing providers never forwards the old provider key.
- HTTP 429: wait and retry manually. No hidden retry charges.
- Portal unavailable: use Record. Enable/disable is explicit, so startup never opens an approval prompt.
- Cancel during network work: result is discarded; wait for timeout/completion before starting again.
- Corrupt settings: preserve/repair the settings file; startup does not overwrite it.
- Corrupt history: app retains it and disables future saves; repair it or explicitly Clear.

## Wayland reliability tests

The native GTK smoke test passed on a private Weston 14 headless compositor,
with the GDK Wayland backend asserted. `tests/run_ui.py --backend wayland` starts
and stops Weston automatically. `--backend x11` uses Xvfb. `tests/run_portal.py`
exercises the real D-Bus protocol against synthetic services without desktop
service activation. Tests never register actual global shortcuts or open a mic.
`tests/run_secret_service.py` tests synthetic credentials against an ephemeral
GNOME Secret Service on a private bus and isolated XDG paths; it never touches the
desktop user's keyring. Its daemon is a test subprocess, not an installed service.

For the temporary extracted Weston used in this session, add its `usr/bin` to
PATH and its `usr/lib/x86_64-linux-gnu` and `usr/lib/x86_64-linux-gnu/weston` to
LD_LIBRARY_PATH. Set WESTON_MODULE_MAP to the semicolon-separated mapping of
`headless-backend.so` and `kiosk-shell.so` to their corresponding files in that
sysroot. Normal system installations do not require these overrides.

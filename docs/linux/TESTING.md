# Verification

All automated fixtures are synthetic. No live API credentials/providers, real
recordings, clipboard contents, screenshots or private session context are used.

Automated coverage includes settings validation/private atomic persistence,
corrupt/future schema preservation, vocabulary, audio conversion/WAV/silence,
lifecycle generations, hold/toggle/repeat/latch transitions, response validation,
no-speech evidence, prompt structure, exact wording/translation, cleanup/edit
failure recovery, bounded history, HTTP multipart and JSON pipeline integration,
redirect rejection and provider-error redaction.

Normal commands from `linux/`:

```sh
cargo fmt --check
cargo clippy --locked --all-targets -- -D warnings
cargo test --locked
```

Native UI and portal protocol tests are deliberately ignored in normal runs.
The runners use **private displays and D-Bus sessions**, not the user's desktop.
Wayland requires Weston; X11 requires Xvfb:

```sh
python3 tests/run_ui.py --backend x11
python3 tests/run_ui.py --backend wayland
python3 tests/run_portal.py
python3 tests/run_secret_service.py
python3 tests/run_desktop.py
python3 tests/run_ui.py --backend wayland --native-insertion
```

It creates private temporary XDG settings/data paths, launches GTK, saves setup
without credentials, copies synthetic text into that isolated display's clipboard,
clears synthetic history, hides/reopens the window and explicitly quits. A private
notification service checks recording banner action labels and stale Stop behavior.
It does not open a microphone, request portal
permissions or read/write Secret Service. This verifies widgets and lifecycle,
not a real user's desktop integration. The clipboard assertion reads back the
same GTK client's synthetic offer; it does not certify cross-application delivery.
Wayland tests use Weston headless with no input seat, and assert that GDK is
actually using Wayland. The ten portal tests use a synthetic service on a private
bus to test approval, events, changed bindings, cancellation, denial/conflicts,
timeouts, session closure, service loss, rapid re-enable cleanup and the host identity
handshake (including older portals without it). No real shortcut is registered.
The GTK regression includes cancellation during settings save and recovery after
explicitly clearing synthetic corrupt history. See STATUS.md for actual run results.

`run_desktop.py` tests the real AT-SPI wire adapter against a separate synthetic
process: Unicode character/byte offsets, GTK-style states without ENABLED, passwords
without reading their text, noneditable fields, selections, text/caret/focus/window
changes, rejected/incorrect/late writes, cancellation, no retry and deregistration.
It also checks StatusNotifier registration, menu layout/actions, unavailable-host
fallback and connection cleanup. Fixture entry tests are helpers, not extra coverage.

`--native-insertion` uses an actual GTK TextView in a separate process and the real
AT-SPI launcher/registry on private buses. For Wayland, Weston is nested inside
private Xvfb to supply a keyboard seat (headless Weston has none). The target still
connects through Wayland, with no inherited display/session bus. Test-only xdotool
focuses the private Weston window; it is never used by the application for injection.
Requires Weston with x11 backend, Xvfb, xdotool and at-spi2-core. The test confirms
actual keyboard focus, inserts synthetic Unicode, verifies read-back and independently
checks the GTK buffer. No browser or GNOME/KDE compatibility is inferred from this.

The Secret Service runner requires `gnome-keyring-daemon`. It starts a disposable
daemon on a private D-Bus session with all XDG data/config/cache/runtime paths
isolated, no display, and a synthetic test password. It verifies the actual
credential adapter's save/read/overwrite/delete operations, then terminates the
daemon and removes its temporary files. It never unlocks the user's keyring.

## Explicit live checks

Only with the desktop user's approval, and after installing the matching Notype
desktop entry, run from `linux/`:

```sh
cargo run --locked --example desktop_check -- --microphone
cargo run --locked --example desktop_check -- --shortcut-registration
cargo run --locked --example desktop_check -- --shortcuts
```

The microphone check captures for three seconds, reports advancing frame count,
then discards samples without WAV encoding, files or networking. Shortcut checks
open no microphone and load no credentials/settings. Registration-only success
does **not** establish keyboard delivery. The full check prints the actual approved
combinations and requires hold press/release plus two toggle press/release cycles.
It has a finite deadline and closes its session afterward. Desktop approval and
saved binding preferences may persist; do not silently reset them. Preferred
triggers are hints, and GNOME may keep existing combinations.

Run `cargo audit --file Cargo.lock --deny warnings` with a current RustSec database
before distribution. No warning/advisory exclusions are part of this project.

## Manual release checklist (pending unless STATUS explicitly says otherwise)

Record distribution/version, session type, compositor/version, audio server,
input device and destination application for each test. Do not attach real content.

1. First launch, keyboard navigation, narrow window, light/dark themes, screen reader.
2. Save keys with locked/unlocked/missing Secret Service; switch endpoints and confirm
   keys are not reused across hosts. Never log keys.
3. Default and selected microphone on direct ALSA, PipeWire ALSA and Pulse ALSA;
   silent input, short recording, two-minute limit, unplug, suspend/resume, busy device.
4. GNOME and KDE on Wayland/X11: explicitly enable portal shortcuts, approve, reject,
   conflict, change preferred shortcut, hold/release, toggle/repeat, disable, restart.
5. Synthetic spoken phrase through authorized providers; inspect output in UI only.
   Timeouts, rate limits, offline, invalid model, empty output, cancel and recovery.
6. Enable automatic insertion and dictate synthetic Unicode into GTK, Qt, Brave and
   terminal fields. Verify supported delivery, unchanged clipboard and Copy fallback.
   Switch focus/edit/move cursor/select text while processing; confirm refusal. Check
   password exclusion, ambiguous result recovery and cancellation without duplication.
   Test manual Copy separately and disclose clipboard manager retention.
7. Explicit-source editing: failure retains source; no unrelated target is replaced.
8. Opt-in history, disabled history, corrupt file, storage failure, clear and restart.
9. Install package in a clean Ubuntu VM, desktop-launch, remove, confirm no process,
   autostart entry or service remains and user data is retained as documented.
10. Run original `make check` on macOS and perform normal dictation smoke test.
11. Close while idle/recording/processing, reopen from launcher/indicator; verify
    Stop/Cancel banners, DND behavior, Quit resource cleanup and indicator absence.

Do not mark microphone, Wayland, GNOME/KDE, Secret Service or successful text
insertion as verified from compilation, synthetic tests or Xvfb.

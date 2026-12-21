# Next-agent handoff

Read STATUS.md and WAYLAND_VALIDATION.md first. This is a functioning native Linux
**development build**, not a production release candidate. The user wants seamless
Wayland operation; do not conceal the failed physical shortcut verification.

## Repository and boundaries

Work remains local/uncommitted on `feat/native-linux-release`, baseline `5d6608f`.
No push, tag, PR, merge or publication. Preserve the root README change and the
untracked `linux/` and `docs/linux/` implementation. macOS Sources, Tests, Makefile,
Info.plist, signing and workflows are unchanged. AGENTS.md requires `make check`
(blocked here by absent macOS tools) and `git diff --check`.

The user approved GNOME shortcut dialogs, a short local microphone check, and a
per-user development desktop entry/icon. Those two files remain under ~/.local/share;
the entry points to this checkout's debug binary. No system packages/services were
installed. Approval does not authorize reading real credentials, clipboard, selected
text, screenshots, or uploading real audio to providers. Automated fixtures stay
synthetic. No telemetry, persistent content logs or insecure credential fallback.

## Architecture and current work

Rust/GTK4 in linux/: CPAL ALSA worker capture (PipeWire/Pulse through ALSA plugins),
bounded in-memory WAV, reqwest/rustls provider pipeline, literal Swift prompts,
exact wording/translation/vocabulary, explicit-source editing/context, manual Copy,
opt-in bounded final-text history and native completion notifications.

Portal adapter owns a private zbus connection per attempt, registers the host app
ID before requests, validates/displays actual bindings, times out/cancels safely,
serializes session teardown and fails closed on malformed release events. GNOME
approval works after adding the Registry handshake and matching desktop metadata.
The desktop can retain older bindings instead of new preferred triggers.

Hardening fixes: preserve physical key latches until release after cancellation or
busy processing; cancel capture on changed bindings; reject conflicting keys for a
shared URL before writing; serialize save/delete with dictation; restore Record
sensitivity after cancel during save; re-enable history after clearing corruption;
strict bounded file reads and worst-case escaped JSON round-trip limits.

Dependencies migrated after RustSec identified retired zvariant/zbus_names crates:
zbus 6.8.0, keyring-core 1.1.0, dbus-secret-service-keyring-store 1.1.0. The store is
explicit (no global/default fallback) and retains service=so.notype.linux,
username=exact provider URL, target=default. Connection authentication is bounded;
real-user unlock behavior still needs verification. Remaining dependency versions
and rationale are in STATUS.md/ARCHITECTURE.md; license inventory was regenerated.

## Verification

36 standard tests (24 core, 4 synthetic capture, 3 credential adapter, 5 local HTTP),
10 private portal tests, and one private GNOME Secret Service round-trip test pass.
The native GTK test passes on Weston Wayland and Xvfb X11, asserting the actual
backend and using private displays/buses/XDG paths. It covers first setup,
settings-save cancellation, synthetic same-client clipboard, history recovery,
notification actions, hide/reopen and explicit Quit. The clipboard check is same-client only; real-GTK direct insertion has separate coverage below.
Clippy with warnings denied, formatting, optimized build, metadata validation,
Python syntax and whitespace checks pass. Root make check cannot pass on Linux.
Cargo-audit 0.23.0 found no remaining warnings/advisories in 286 locked packages
against 1,667 advisories with --deny warnings; no exclusions were added.
The optimized Debian development package is in linux/dist/; packaging checks do
not establish clean installation/removal or compatibility with older Ubuntu.

Authorized default microphone check passed: three seconds of advancing frames,
no encoding, saving or uploading. It does not certify quality or all audio routes.
GNOME returned actual bindings Alt+Space (hold), Ctrl+Alt+Space (toggle). The user
reported key presses, but no matching physical events were observed before the
bounded diagnostic timed out, including a fresh session after zbus 6 migration.
This remains a release blocker. Do not claim GNOME hold/toggle is verified.

## Continue directly

Latest request was cross-app delivery (especially Brave), background operation and
recording UI. New defaults: run_in_background=true, recording_popup=true,
automatic_insertion=false. ui.rs hides on close, keeps the application held, reopens
from launcher/indicator and explicitly quits with resource cleanup. tray.rs exports
StatusNotifierItem/dbusmenu Open/Toggle/Cancel/Quit. Banners provide Stop/Cancel
without mapping a focus-stealing window. No permanent waveform overlay or autostart.

insertion.rs listens for focused AT-SPI events only when opted in. One-use target
tickets preserve the same field, active window, text and caret; direct InsertText is
verified by read-back. It skips passwords/selections/read-only/own/oversized fields,
never retries ambiguous writes, and keeps snapshots out of providers/history. GTK4
does not expose ENABLED; use SENSITIVE+EDITABLE+FOCUSED and active window. No atomic
compare-and-write exists; sent writes cannot be recalled on timeout/cancellation.

New test commands: `tests/run_desktop.py` for synthetic separate-process AT-SPI and
tray wire tests; `tests/run_ui.py --backend wayland --native-insertion` for a separate
real GTK TextView with real private AT-SPI. Nested Weston gets a keyboard seat from
private Xvfb; the target connects through Wayland. Unicode write/read-back/buffer
verification passed. xdotool is test-only. Brave/GNOME/KDE compatibility is still
pending. The user reported provider transcription works; their key/content was not
inspected or used in tests. Watcher restart recovery and real banner/DND checks remain.

1. Use DEVELOPMENT.md's temporary PKG_CONFIG_PATH/LIBRARY_PATH if native headers
   remain missing. The downloaded SDK/Weston/Xvfb are under /tmp; do not turn this
   temporary prefix into release configuration or install packages without consent.
2. Resolve physical GNOME shortcut events interactively with the user and unused
   desktop-assigned combinations. `cargo run --example desktop_check -- --shortcuts`
   reports registration stages, actual combinations and each event, with no mic.
   `--shortcut-registration` verifies only approval. Do not confuse its success
   with event delivery. Never reset desktop preferences or permissions silently.
3. Repeat private tests with `python3 tests/run_portal.py`, `run_secret_service.py`,
   and `run_ui.py --backend wayland|x11`, from linux/. Normal `cargo test --locked`
   intentionally ignores the private-desktop tests. The Secret Service runner
   launches an ephemeral daemon with synthetic data, isolated from the user's keys.
4. Validate the implemented opt-in AT-SPI adapter on Brave/GTK/Qt/terminals and real GNOME/KDE. Retain safeguards and fallback. Add selection/context only with separate opt-in and tests. Verify tray restart and banners/DND.
5. Add stable microphone IDs/native discovery, provider fallback/retry,
   UI/accessibility polish and remaining parity features. Inspect ui.rs before
   extending orchestration; it is large and should be split with regression coverage.
6. Choose a minimum Ubuntu ABI, validate clean install/removal, AppImage/Flatpak,
   real keyring unlock and live-provider tests with explicit consent, then macOS
   checks and privacy review. Nothing is authorized for publication or pushing.

Pay particular attention to portal.rs (wire/lifecycle), shortcuts.rs (key latches),
ui.rs (workers/control state), capture.rs/audio.rs (driver lifetime), credentials.rs
and security.rs (high-risk storage), provider.rs/pipeline.rs (request boundaries),
config.rs/history.rs (privacy/persistence), and packaging/deb.py (ABI/licenses).

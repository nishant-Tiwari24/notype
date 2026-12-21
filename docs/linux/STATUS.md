# Notype Linux — authoritative development status

## Objective and release assessment

Build a maintainable native Linux dictation application alongside the intact macOS
Swift/Make app. This session delivers an initial functional implementation and
reviewable local build, **not a production-quality release candidate**. The final
mission is incomplete. Do not merge or publish based on compile/test success alone.

Baseline `5d6608f`; local branch `feat/native-linux-release`. No push, PR, commit,
merge, tag or release was performed. macOS Sources, Tests, Makefile, versions,
entitlements and signing/release workflows remain unchanged. Only the root README
is amended outside the isolated Linux code and documentation.

## Architecture and choices

- Rust library: configuration/private atomic persistence, pipeline orchestration,
  transcript/prompt validation, history, lifecycle and shortcut state reducers.
- Native GTK4 binary: first-run settings, dictation/recovery UI, microphone selection,
  vocabulary/custom prompt/exact-wording/language settings, history and About.
- CPAL/ALSA: native-rate f32/i16/u16 to mono PCM16 in-memory WAV, bounded 120-second
  recording and three-second frame watchdog. PipeWire/Pulse compatibility requires
  their ALSA plugins. No direct PipeWire/libpulse source adapter yet.
- reqwest/rustls worker requests: multipart transcription and chat cleanup,
  URL validation, no redirects, bounded responses, finite timeouts and generic errors.
- zbus GlobalShortcuts: dedicated connection per registration, bounded approval,
  cancellation and cleanup at every stage, validated/visible approved bindings,
  binding-change and portal-restart detection, one-click recovery, and host identity
  registration before requests. GNOME approval succeeded; physical key delivery
  is not yet verified. See WAYLAND_VALIDATION.md for the live-test evidence.
- keyring-core with explicit DBus Secret Service: URL-scoped credentials, explicit deletion, no plaintext
  fallback. Keys never enter config/history/logs.
- GDK clipboard: explicit Copy; optional AT-SPI direct insertion with a starting-field snapshot, focus/text/caret validation, one write and read-back confirmation.
- No external AI context capture. Editing/spelling context use explicit user input. Insertion snapshots stay local and require opt-in.
- GApplication background hold/close-to-hide, explicit Quit/reopen, StatusNotifierItem menu and native recording/progress banners with Stop/Cancel.

Libadwaita, native PipeWire, automatic selection/context and broader desktop support remain deferred. See ARCHITECTURE.md for repository audit,
dependency rationale, data flow and platform references.

## Reused macOS behavior

Groq base URL, `whisper-large-v3` / `openai/gpt-oss-20b` defaults, separate provider
URLs/keys, 20s configurable timeout, Whisper verbose JSON, conservative stock-phrase
no-speech evidence, literal cleanup and edit prompts copied verbatim, instruction
marker/overlap guard, hold/toggle latch/repeat semantics, retained raw/source fallback.
Linux retains fewer history fields, defaults history off and forbids automatic
screen/provider-context capture. Local field reads require insertion opt-in. These are deliberate privacy differences, not full parity.

## Implemented

- Native single-instance launch/window, first-run provider settings and persistence.
- Configurable microphones and recording lifecycle; no temporary audio files.
- Transcription-to-cleanup integration, exact wording, output language, custom prompt,
  validated/deduplicated vocabulary, raw recovery and editing-source recovery.
- Explicit-source voice editing and context spelling references.
- Worker-owned audio creation/teardown and asynchronous device enumeration keep GTK
  responsive. A single-device lease prevents overlapping microphone sessions.
- Async provider work, status/progress, cancellation generation guards and no duplicate
  completions. Cancel cannot retract sent requests; new recording waits for the old
  worker to finish. Cancellation now prevents later pipeline stages and credential
  lookups from starting after it is observed. Settings cannot change during recording
  or outstanding work. Notifications open the retained result when activated.
- Secure credential save/delete/load, private XDG files, bounded opt-in final history,
  corrupt-file preservation, explicit clipboard copy/copy-again, native notifications.
- Portal shortcut adapter and desktop-unavailable status. No permission request at launch.
- Held keys must be released before they can start a new recording after cancel or
  a busy pipeline. Changed desktop bindings cancel capture safely. Preferred keys
  never override the desktop's already-approved bindings silently.
- Settings/history round-trip at their maximum escaped JSON sizes; oversized files
  fail without accepting a truncated valid prefix. Shared provider URLs reject
  conflicting new keys before a credential write. Credential changes cannot race
  dictation or other credential operations. Cancel during settings save no longer
  strands Record disabled; clearing corrupt history re-enables its opt-in control.
- Unit/integration/UI tests, desktop entry, AppStream metadata, icon reuse, Debian
  packaging with dependency-derived library requirements and bundled source notices.

## Partial, unsupported and known limitations

- Insertion depends on target accessibility; Brave, Qt, terminals, Electron and real GNOME/KDE need checks. Cross-window original-field delivery, automatic selection/replacement, clipboard preservation, AI context capture, screenshots and login autostart are absent.
- AT-SPI cannot atomically compare and write. Focus/text changes can race the final RPC; a timed-out write may still complete. Ambiguous writes are retained, never retried.
- Indicator requires a StatusNotifier host; watcher restart recovery is pending. Reopen via launcher without a tray. Banners follow desktop duration/DND; no permanent waveform overlay.
- Portal support is not universal; no separate X11 grab backend. Modifier-only,
  sided modifiers, double tap, copy shortcut, per-shortcut cleanup overrides are absent.
- Shortcut changes are displayed from the compositor. Preferred triggers are hints;
  the desktop may retain previous choices. Change approved combinations in desktop
  settings. No automatic re-approval prompt is opened.
- Microphone names are used as selection identities; duplicate names/hotplug/suspend
  require improvement. Device operations now run on a dedicated worker. A native
  driver call cannot be forcibly interrupted; cancellation discards its eventual
  result, and a single-device lease blocks overlapping capture until it exits.
- No realtime WebSocket, cleanup fallback model/cooldown, provider model discovery,
  audio retry, per-history-item operations, typewriter extras or Linux updater.
- Full multilingual subtitle-credit filtering/prompt-echo guard parity is incomplete.
  EMPTY handling is conservative and uses a shorter word threshold than Swift.
- Settings/credentials span separate storage systems; partial credential saves are
  reported if a later step fails. Blank keys preserve existing entries; matching URLs
  share one key. Old URL entries remain until explicitly removed.
- Keyring operations can wait for desktop unlock. A daemon/client error must remain
  visible; no plaintext or insecure fallback may be added.
- GUI uses standard GTK controls; layout/accessibility/theme polish needs human review.
- AppImage/Flatpak are not implemented; do not claim universal Linux support.

## Dependencies and environment

Test host: Ubuntu 26.04.1 x86_64, Rust/cargo 1.99.0. Runtime GTK 4.22.4.
Missing native dev packages were downloaded/extracted under `/tmp`, never installed
system-wide. No privileged packages or services were changed. With explicit user
approval, a per-user development launcher/icon were installed and GNOME shortcut
approval was exercised. The launcher points to this checkout's debug binary.

Direct lockfile versions: gtk4 0.9.7, CPAL 0.15.3, zbus 6.8.0, keyring-core 1.1.0,
dbus-secret-service-keyring-store 1.1.0,
reqwest 0.12.28, serde 1.0.230, serde_json 1.0.157, thiserror 2.0.21,
url 2.5.9, tempfile 3.27.0, zeroize 1.9.2, tokio 1.55.0, futures-util 0.3.34.
The declared Rust floor is 1.89, matching the highest dependency-declared floor;
that toolchain itself has not been tested, so use current stable. Dependency major updates and a real minimum-toolchain
check are release work. Full declared-license inventory: DEPENDENCIES.md.
Cargo-audit 0.23.0 was built under `/tmp`. Its scan of 286 locked dependencies
against 1,667 RustSec advisories passed with `--deny warnings`; no advisories were
ignored. It initially flagged retired zvariant/zbus_names packages, which were
removed by the zbus 6/Secret Service migration. Re-run before any release.

## Build/test commands

See DEVELOPMENT.md for normal prerequisites and temporary local SDK instructions.
From `linux/`:

```sh
cargo build --locked
cargo fmt --check
cargo clippy --locked --all-targets -- -D warnings
cargo test --locked
python3 tests/run_ui.py --backend x11
python3 tests/run_ui.py --backend wayland
python3 tests/run_portal.py
python3 tests/run_secret_service.py
python3 tests/run_desktop.py
python3 tests/run_ui.py --backend wayland --native-insertion
cargo build --locked --release
SOURCE_DATE_EPOCH=$(git log -1 --format=%ct) python3 packaging/deb.py
```

`cargo test --locked --no-default-features` tests core without GTK/audio headers.
Root `make check` remains required on macOS before merge. `git diff --check` applies
on Linux. Local loopback tests require socket access in restricted sandboxes.

## Verification results

- Full debug desktop build: passed.
- Full desktop static check, formatting and Clippy with warnings denied: passed.
- Main suite: 36 passed (24 core, 4 synthetic capture worker, 3 credential-store,
  5 loopback HTTP). Tests include maximum escaped persistence, held-key rearming,
  conflicting credential rejection, HTTP size limits and timeout/recovery.
- Private D-Bus portal suite: 10 passed (approval/signals/changed bindings,
  denial/conflicts, cancellation during create/bind, deadline, restart, closure,
  rapid re-enable, malformed release, same-connection host identity, rejected identity and legacy
  portal compatibility). This caught and fixed changed error typing in zbus 6.
- Private GNOME Secret Service: 1 passed, synthetic credential save/read/overwrite/
  delete on a disposable keyring and private bus. Existing desktop credentials were
  never read; locked/missing real-user keyring behavior remains pending.
- Optimized release build: passed.
- Native GTK setup/result-action/local-clipboard/history/shutdown test passed on
  both private Weston 14 headless **Wayland** and Xvfb **X11**. GDK backend type is
  asserted. Tests isolate runtime/config/data, remove inherited display addresses
  and disable D-Bus service activation. Clipboard check is same-client synthetic
  data, not cross-application paste. This is not GNOME/KDE integration certification.
- Desktop entry and AppStream metadata validation: passed (one pedantic AppStream hint).
- Root `make check`: attempted, blocked by absent xcrun/swiftc/macOS SDK.
- Read-only host capability check: Ubuntu GNOME Wayland, GlobalShortcuts version 1.
- Authorized live default microphone check: passed, three seconds of advancing
  frames; audio discarded without encoding, saving or provider traffic. This does
  not verify audio quality, all devices, hotplug or a particular PipeWire route.
- GNOME host registration and shortcut approval: passed after adding Registry
  registration and the matching desktop entry. Physical press/release verification
  did not pass (no events before deadline); approval alone is not certification.
  No KDE or real-user Secret Service verification,
  automated live-provider or browser paste test has passed in this session. The user independently reported successful transcription; no key or real transcript was inspected or used by the agent. New real-GTK insertion evidence is recorded below.

## Packaging

### Background and insertion follow-up

Implemented close-to-background (default on), launcher/indicator reopen, Quit cleanup,
and native banners with Stop/Cancel actions. Automatic insertion is default-off and
must be saved in Settings. Start from a global shortcut in the destination field;
Record inside Notype intentionally falls back to manual Copy. Edit Mode also remains
manual replacement. Notype never starts audio on launch or when closing the window.

`insertion.rs` captures a one-use AT-SPI ticket; passwords, selected text, noneditable,
own-process and oversized fields are refused. Focus/text/caret and active ancestor
window must remain unchanged. GTK exposes SENSITIVE without ENABLED; the real GTK
test caught and fixed that mismatch. Cancellation racing confirmed/ambiguous delivery
retains the outcome for recovery. No provider/prompt or credential changes in this follow-up.

New verification: `run_desktop.py` covers separate-process synthetic AT-SPI Unicode,
GTK state compatibility, change protection, refusal, cancellation and no retry, plus
StatusNotifier menu/dispatch/cleanup and unavailable-host fallback. The updated UI
regression checks hidden-window reopen, Quit, banner action labels and stale Stop.
`run_ui.py --backend wayland --native-insertion` passes actual GTK TextView insertion
and independently verifies its buffer, using real AT-SPI on private buses and nested
Weston. Private Xvfb supplies a keyboard seat; the target uses Wayland. Fixture helper
tests are not counted as separate coverage. This is not Brave or GNOME certification.
The same real GTK insertion test also passed directly on isolated Xvfb X11. Standard
suite: 36 passed; Clippy, formatting, dependency audit and metadata checks passed.
The new persistence fixture initially violated the required private-directory mode;
it now tests saving into an application-created private directory. macOS make check
was rerun and remains blocked by unavailable xcrun/swiftc/SDK, with no macOS edits.

Attention: `insertion.rs` is a high-risk local privacy/write boundary; `tray.rs`
exposes desktop actions; ui.rs remains large. `tests/native_insertion.rs` and
`tests/nested_weston.py` must remain isolated synthetic fixtures. Test-only xdotool
focuses the private Weston window; the app never depends on it for insertion.

### Local package

Debian builder and optimized local artifact completed. Two builds from the same
binary/source timestamp produced byte-identical archives. Extraction, desktop entry
and package metadata checks passed. No installation/removal was performed.
Artifact: `linux/dist/notype-linux_0.1.0_amd64.deb` (ignored by Git).
Derived runtime dependencies: libasound2t64 >=1.0.29, libc6 >=2.34, libdbus-1-3 >=1.10,
libgcc-s1 >=4.2, libglib2.0-0t64 >=2.54, libgtk-4-1 >=4.0.
`dpkg-shlibdeps` emitted build-host usr-merge diversion/staging warnings; package
installation in a clean VM remains mandatory. It derives ABI
dependencies from the build host; Ubuntu 26.04 output must not be advertised for older
distros. Baseline build/clean install/removal are pending. Builder stages files,
normalizes archive timestamps/ownership, includes Linux dependency license notices
and never installs/publishes. AppImage and Flatpak remain explicit release blockers.

## Next engineering priorities

1. Run manual checklist on authorized hardware/desktop. Fix capture routing, hotplug,
   keyring and portal lifecycle issues before adding more integrations.
2. Add stable audio identities and native PipeWire/Pulse discovery if justified.
   Device setup now runs on a worker; keyring unlock and native driver interruption
   still need manual recovery tests.
3. Validate the implemented opt-in AT-SPI adapter against Brave, GTK, Qt and terminal fields on GNOME/KDE. Keep conservative safeguards and Copy fallback. Automatic selection/context remains future work.
4. Validate background/indicator/banners on GNOME/KDE, add watcher restart recovery, and resolve physical shortcut delivery. Approval/protocol tests alone are insufficient.
5. Finish provider fallback/timeout cancellation, multilingual filtering and retry UI;
   refine setup, accessibility and history operations.
6. Build/test on the chosen oldest Ubuntu baseline, audit dependencies/MSRV/licenses,
   verify clean Debian install/remove, then implement AppImage and Flatpak.
7. Run macOS checks, privacy review and documented manual tests before any merge.

## Attention areas for the next agent

`linux/src/ui.rs` owns orchestration, settings commit and lifecycle; split it as UI
work grows. `audio.rs` owns capture/stream cleanup. `portal.rs` owns D-Bus lifetimes.
`examples/desktop_check.rs` contains explicitly invoked, content-free live checks;
never run them without the desktop user's consent. `credentials.rs` has mockable
credential write/delete rules; `security.rs` binds only the Secret Service store.
`provider.rs`/`pipeline.rs` own high-risk request and prompt/data boundaries.
`config.rs`/`security.rs`/`history.rs` own high-risk storage. `packaging/deb.py`
must retain deterministic staging, ABI derivation and license checking. None of
these adapters may silently expand data transmission or claim unconfirmed writes.

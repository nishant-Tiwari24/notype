# Linux architecture and repository investigation

Baseline: `5d6608f`, originally clean `main`; local work is on
`feat/native-linux-release`. No remote changes, release workflow changes, version
changes to macOS, or Swift rewrites. Upstream identity and MIT license are retained.

## macOS implementation

The root Makefile discovers production Swift automatically and explicitly lists
test dependencies. There is no SPM or Xcode project. CI runs `make check` on macOS;
dev/main and semver release workflows possess signing credentials and remain
untouched. CONTRIBUTING and AGENTS require deterministic fixtures and manual
verification for desktop, permissions, audio and clipboard behavior.

The Sources and Tests directory inventories and declaration maps were reviewed,
with detailed investigation of these areas:

| Component | Existing responsibility and Linux disposition |
| --- | --- |
| App / AppDelegate | SwiftUI menu-bar entry, setup/settings windows, lifecycle and updater scheduling. Replaced by single-instance GTK Application/window. |
| AppState | Main-actor pipeline, preferences, keychain, shortcuts, context, recording, cleanup, insertion, retry/history. Split into Rust UI orchestration, recording lifecycle and provider-independent pipeline. |
| AudioRecorder | AVCapture/CoreAudio device selection, buffering, PCM conversion, watchdog and cleanup; file-backed capture and streaming PCM16. Replaced by CPAL callbacks, bounded mono PCM16 memory and WAV encoding. No pause/resume feature was found to port. |
| TranscriptionService | OpenAI multipart `/audio/transcriptions`, separate URL/key, model/language, 20s configurable timeout. Whisper uses verbose JSON; other models use JSON. Linux ports this contract and rejects malformed success responses. |
| RealtimeTranscriptionService | WebSocket session configuration, PCM appends, commit/finalization and fallback. Deferred, not represented as working. |
| PostProcessingService | Literal cleanup, selected-text transformation, custom prompts, vocabulary, output-language directives, model fallback and cooldowns. Linux copies the two default prompts verbatim from source and implements one-model processing with visible raw/source fallback. |
| TranscriptTextCore | Conservative stock-phrase suppression only with no-speech evidence, subtitle credit matching and instruction-execution/output guards. Linux ports initial stock phrases and a subset of output guards; broader multilingual parity remains. |
| ShortcutCore / HotkeyManager | Exact matching, sided modifiers, hold/toggle transitions, latch, optional double-tap and per-shortcut cleanup. Linux has portal activation/deactivation with tested hold/toggle/repeat rules; desktop owns actual conflict resolution. |
| AppContextService | Accessibility metadata/selected text and optional screenshot/context inference. Linux does not silently replicate capture; explicit supplied text is the current fallback. |
| AppTextInsertionCore / Target | Validated field snapshots, direct writes, paste fallback and duplicate suppression. Linux ports conservative target validation through opt-in AT-SPI; it refuses cross-window delivery and uses explicit Copy fallback. |
| AppState clipboard integration | Preserves pasteboard items, delayed restore and original-field focus handling. Linux Copy explicitly replaces clipboard and keeps result available. No restoration promise. |
| KeychainStorage / APIConfigurationDraft | Secure provider credentials and validated settings application. Linux Secret Service entries keyed by provider base URL; no plaintext fallback. |
| PipelineHistoryStore / Item / Retry | CoreData local pipeline details, selected/context/prompt data, audio references, trimming and recoverable retries. Linux opt-in bounded final-text-only history deliberately retains less sensitive data. |
| SettingsView / SetupView | Full provider/shortcut/privacy setup and settings. GTK tabs expose implemented controls, disclosure and capability limitations. |
| UpdateManager | GitHub release selection/download/replacement with macOS validation. No Linux updater/network polling. Use distribution packaging. |
| Other modules | Typewriter UI/store/sounds, Bluetooth warmup, voice routing, vocabulary notifications, audio interruption, timers and network state are additional macOS behavior, not implicit Linux parity. |

Existing dependency-free Swift tests cover providers/prompts, transport timeout,
shortcut matching/session transitions, audio timing, insertion/selection capture,
history retry, keychain migrations, semantic versions and typewriter logic. Linux
fixtures remain synthetic and never call a real AI provider.

## Chosen stack and boundaries

Rust owns settings, provider transport, state and audio; GTK4 owns native widgets,
clipboard, application lifecycle and notifications. Core code builds without the
`desktop` feature. GTK default styling supplies theme/keyboard behavior; libadwaita
is deferred until interaction and supported-baseline verification, avoiding another
native dependency at this stage. No browser renderer is involved.

CPAL 0.15 uses ALSA on Linux. PipeWire/PulseAudio compatibility is through installed
ALSA plugins (default, pipewire or pulse device), **not a direct native PipeWire
backend**. This is a practical initial backend with direct ALSA fallback; native
Pulse/PipeWire source discovery and device identity remain work. libpulse's async
API was evaluated; it adds a separate event loop and cancellation lifecycle that
needs dedicated testing. Capture accepts f32/i16/u16, downmixes to mono at native
sample rate, bounds memory/time to 120 seconds and reports callback/device errors.

HTTP uses reqwest/rustls, finite timeouts, response-size limits and no redirects.
Only HTTPS and explicit loopback HTTP are accepted. Keys are bound to provider URL
so changing hosts never silently reuses another provider's key. No auto-retries of
potentially billable POSTs; retry is explicit through a new recording for now.

`Provider` is the test seam. `Lifecycle` generations reject stale completion and
`Session` reduces shortcut transitions. CPAL `Recorder` owns capture lifetime;
capture worker owns stream creation/destruction (GTK never waits for it);
portal adapter owns D-Bus session; GTK owns clipboard. Workers send results to the
main loop, which alone touches widgets. No user-content diagnostics are emitted.

GlobalShortcuts through zbus works only where the portal backend implements it.
The initial ashpd adapter was replaced because its shared connection made cancellation
of pending registration and owner-lifetime tests harder to isolate. The dedicated
connection now closes pending requests and sessions, validates both returned bindings,
tracks binding changes and fails closed on portal/session loss. A private D-Bus mock
exercises the actual protocol, including responses delivered before method replies.
User explicitly starts registration; desktop can approve/change/reject bindings.
X11 without this portal currently uses the same visible window fallback. No root,
uinput, shell-based capture, xdotool or permission changes.

`insertion.rs` uses opt-in AT-SPI focus events and a one-use delivery ticket captured
at recording start. A dedicated worker validates the unique bus owner/object, active
window ancestor, editable/sensitive/focused states, absence of selections/password
role, and unchanged text/caret before InsertText. It verifies the complete resulting
field afterward, never retries an ambiguous write, and preserves transcripts for
explicit Copy. GTK4 exposes SENSITIVE without ENABLED; requiring ENABLED incorrectly
rejects working GTK fields. A real GTK Wayland regression covers this compatibility.
Snapshots remain local and are not provider context. RPCs have finite deadlines.
There is no atomic compare-and-insert API; a late write or concurrent target change
is a documented remaining risk. No cross-window original-field delivery is claimed.

`tray.rs` implements StatusNotifierItem and dbusmenu using the existing zbus dependency.
GTK owns a GApplication hold for optional close-to-background, explicit Quit cleanup,
and launcher reopen. Native notification banners provide recording/progress and
Stop/Cancel actions without mapping a focus-stealing toplevel. GNOME does not expose
a universal nonactivating layer-shell overlay; native notifications obey desktop
visibility/duration/DND policy. The app does not use uinput or shell-based injection.
Tray watcher restart recovery and a permanent waveform overlay remain future work.

## References consulted

- [AT-SPI EditableText protocol](https://github.com/GNOME/at-spi2-core/blob/main/xml/EditableText.xml)
- [AT-SPI Accessible protocol](https://github.com/GNOME/at-spi2-core/blob/main/xml/Accessible.xml)
- [GTK AT-SPI state reporting](https://github.com/GNOME/gtk/blob/main/gtk/a11y/gtkatspicontext.c)
- [StatusNotifierItem specification](https://www.freedesktop.org/wiki/Specifications/StatusNotifierItem/StatusNotifierItem/)

- [Groq transcription API](https://console.groq.com/docs/speech-to-text)
- [Groq model catalog](https://console.groq.com/docs/models)
- [GTK Rust bindings](https://gtk-rs.org/gtk4-rs/stable/latest/docs/gtk4/)
- [CPAL backends and capture](https://docs.rs/cpal/latest/cpal/)
- [PulseAudio bindings](https://docs.rs/libpulse-binding/latest/libpulse_binding/)
- [GlobalShortcuts specification](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.GlobalShortcuts.html)
- [ashpd GlobalShortcuts](https://docs.rs/ashpd/latest/ashpd/desktop/global_shortcuts/index.html)
- [Secret storage core](https://docs.rs/keyring-core/1.1.0/keyring_core/)
- [Explicit Secret Service store](https://docs.rs/dbus-secret-service-keyring-store/1.1.0/dbus_secret_service_keyring_store/)
- [Host portal identity registration](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.host.portal.Registry.html)

## Production hardening decisions

Native clients register `so.notype.linux` through the host Registry on the same
dedicated connection, before any shortcut request. The first real GNOME check
exposed this missing handshake despite the advertised GlobalShortcuts interface.
The installed desktop entry must have the matching ID. Older portals without the
Registry keep their legacy identity behavior; actual registration rejection fails
closed. Progress distinguishes identity, session creation and approval.

The RustSec audit found the standalone zvariant/zbus_names crates retired into
zbus 6. The adapter now uses zbus 6.8's native Variant types. Secret storage uses
keyring-core 1.1 plus the explicit maintained dbus-secret-service-keyring-store
1.1, keeping the same service, username and default target attributes. Bus
authentication has a ten-second connection deadline; interactive keyring unlock
still needs manual verification. No plaintext, kernel-keyring or automatic store
selection fallback is compiled. See DEPENDENCIES.md for the updated inventory.

Shortcut recording state is separate from physical key-down latches, preventing
autorepeat from restarting capture after cancellation or a busy pipeline. Portal
disconnect clears latches because the old session can no longer deliver releases.
Changed bindings cancel an active recording. Desktop-approved combinations are
authoritative; a desktop may retain them when a client changes preferred triggers.

Configuration and history size bounds cover worst-case JSON escaping and check
one byte beyond the limit before parsing. A valid truncated prefix is never
accepted as a complete file. Credential writes reject two conflicting keys for a
shared provider URL before touching Secret Service. Save/delete operations are
serialized with dictation; no credentials or real user content enter tests.

Bindings use established compatible minor versions recorded in Cargo.lock. They
are not asserted to be the newest major versions. Updating them and checking
advisories/MSRV/licenses is part of release qualification.

# Wayland validation and remaining blocker

Goal: a reliable Ubuntu GNOME Wayland release. This is a development build, not
production approval or a zero-error guarantee. All source changes remain local.

## Verified on the development host

Host: Ubuntu 26.04.1, GNOME Wayland; xdg-desktop-portal 1.21.1,
xdg-desktop-portal-gnome 50.0, GNOME control center 50.3. GlobalShortcuts version 1.

| Check | Result | Limits |
| --- | --- | --- |
| Default microphone, three seconds | Passed; frames advanced, audio discarded | No quality, routing, unplug or suspend assessment |
| Host Registry handshake | Passed after implementing it on the dedicated connection | Requires matching installed desktop metadata |
| Real GNOME shortcut approval | Passed; both assigned bindings returned | Does not prove physical key delivery |
| Real hold/release and toggle events | **Did not pass: timed out without received events** | Must resolve before a Wayland release |
| Private portal protocol | 10 tests passed | Synthetic service, not a compositor certification |
| Native GTK on Weston 14 headless | Passed with actual Wayland backend asserted | No physical keyboard, same-client clipboard only |
| Native GTK on Xvfb | Passed | Does not certify real X11 shortcuts |
| Core, audio worker, credentials, loopback HTTP | 36 tests passed | Synthetic fixtures; no live providers |
| Private GNOME Secret Service | Passed save/read/overwrite/delete | Disposable keyring; no real-user unlock/migration test |
| RustSec audit | Passed with warnings denied | Recheck advisory database before release |
| Real GTK AT-SPI insertion | Passed Unicode write/read-back/buffer validation on private nested Weston Wayland | Virtual test seat; not Brave/GNOME/KDE certification |
| Background and banners | Private GTK hide/reopen/Quit and notification actions pass | Real desktop presentation/DND/indicator pending |
| Insertion and tray protocols | Separate-process change/cancellation/no-retry and menu/cleanup tests pass | Synthetic data and private buses |

## Live shortcut investigation

The first live attempt failed because the native app did not register its host
identity. Merely checking the GlobalShortcuts version missed this. The adapter now
calls Registry.Register before any portal method on the same dedicated connection.
Older portals without Registry are covered by a regression test. The zbus 6
migration changed standard D-Bus error representation; that compatibility test
caught the difference and it was fixed.

The user explicitly approved the local microphone check, GNOME approval prompts,
and installation of a per-user development launcher/icon. No privileged packages,
services or system settings were installed or changed. The first interactive
attempts timed out or were rejected before binding. A later attempt, and a fresh
attempt with zbus 6, returned both approved bindings. GNOME retained **Alt+Space**
for hold and **Ctrl+Alt+Space** for toggle instead of the suggested combinations.
Only Notype's newly saved shortcut settings were read to confirm that discrepancy.
The user reported testing keys, but the diagnostic never confirmed physical events,
and the final fresh session reached its key-test deadline. Do not mark hold/toggle
on GNOME as verified. Binding conflicts and the desktop event path still need an
interactive investigation. Alt+Space can overlap desktop window commands; choose
unused combinations through desktop settings when retesting, with user approval.

The diagnostic now prints the actual assigned combinations and each received
press/release. It closes its session after success, failure or deadline. No test
reads clipboard, captures screenshots, uploads audio or uses live provider keys.
The per-user development launcher remains installed and points to the local debug
build; removal details are in INSTALLATION.md. Approved GNOME preferences may
remain after the session closes. They were not silently reset.

## Implemented recovery

- Bounded/cancellable identity, session and approval stages; dedicated D-Bus
  connections and serialized teardown before rapid re-enable.
- Fail closed on portal loss, invalid bindings or malformed release events.
- Display actual bindings; cancel recording if they change. Held-key repeats cannot
  restart recording after cancellation or processing until a release arrives.
- Audio initialization/teardown and enumeration run outside GTK with an exclusive
  device lease and stalled-frame watchdog. A native blocked driver is not killable.
- Explicit clipboard copying retains the transcript and does not claim insertion.
- Settings/credential operations are serialized; storage limits preserve round-trip
  correctness. Settings cancellation and corrupt-history recovery have UI coverage.

## Remaining release gates

Physical GNOME shortcut delivery, KDE, Brave/browser insertion, provider dictation with an
explicitly authorized account, audio quality/hotplug, real-user keyring unlock,
clean package install/removal, and macOS checks remain unverified. The user reported successful provider transcription; the agent made no live-provider call. Opt-in insertion now has real GTK Wayland evidence but remains app-dependent. Automatic selection/context/replacement, cross-window original-field targeting, AppImage and Flatpak remain absent. See STATUS.md and CODEX_HANDOFF.md.

# Feature parity

“Implemented” means code exists, not hardware or cross-desktop certification.
See TESTING.md for actual evidence. Linux is not release-ready.

| macOS capability | Linux implementation | Remaining |
| --- | --- | --- |
| Native menu-bar app/setup | GTK single-instance window, first-run settings, close-to-background, reopen/Quit, StatusNotifier indicator | Actual GNOME/KDE indicator checks, watcher restart recovery, guided setup verification |
| Microphone/default selection | Async CPAL ALSA enumeration and selected name; native-rate mono WAV in memory; default-input frame delivery checked on the host | Audio quality, route/disconnect tests; stable IDs and native PipeWire discovery |
| Hold and toggle | GlobalShortcuts with host identity registration, approved binding display, cancellation/restart recovery; GNOME approval exercised; reducer and private D-Bus tests | Physical key delivery, GNOME conflicts/release, KDE tests; X11 fallback adapter |
| Double tap, sided modifiers, per-shortcut cleanup | Unavailable | Full shortcut semantic parity |
| Recording indication/progress/cancel | Worker-owned capture, native recording/progress banners with Stop/Cancel, two-minute cap, watchdog and generation guards | Floating waveform/meter, banner visibility follows desktop policy; cancel cannot recall sent HTTP/writes |
| Groq/OpenAI-compatible transcription | Multipart, model, language, URL-specific key, timeout, strict JSON | Real-provider smoke test by maintainer; retries |
| Silence filtering | Local empty/quiet guard and conservative stock phrase evidence | Full multilingual subtitle-credit catalog |
| Realtime streaming | Unavailable | WebSocket adapter and fallback |
| Literal cleanup | Original default prompt, validated output, raw fallback | Full Swift execution guard, cooldown/fallback model parity |
| Exact wording and output language | Skip cleanup unless translation/editing; output-language prompt | Multilingual manual evaluation |
| Vocabulary/custom prompt | Validated local terms and explicit prompt preferences | Project profiles (not an existing macOS profile feature) |
| Edit Mode | Explicit pasted source + spoken instruction, source retained on failure | AT-SPI selected-text retrieval and validated replacement |
| Context-aware cleanup | Explicit supplied spelling text | AT-SPI opt-in metadata and minimal context; no screenshots |
| Focused application insertion | Opt-in AT-SPI focused field snapshot, change/caret/focus checks, direct InsertText and read-back verification; real GTK Wayland test | Brave/other browser apps, GNOME/KDE manual verification; explicit Copy fallback |
| Paste Again | Copy retained result again; automatic writes are never retried | Global copy shortcut |
| Original-field insertion | Same starting field only while still focused; switching windows refuses insertion | Cross-window/background original-field workflow remains unsupported |
| Clipboard preservation | No implicit modification; Copy is explicit replacement | Multi-format restoration for future automatic paste |
| Pipeline history | Opt-in final-text history (100), viewing and clear | Individual delete/retry/export; no audio/prompt/context persistence |
| Secure credentials | Secret Service; no silent fallback | Manual locked/unlocked/unavailable keyring tests |
| macOS extras | Typewriter, Bluetooth warmup, routing, sound and updater unavailable | Evaluate individually, not required for basic Linux dictation |
| Distribution | Local Debian packaging | Clean install/remove verification, AppImage, Flatpak, baseline ABI builds |

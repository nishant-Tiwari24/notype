# Windows feature parity

“Implemented” means code exists, not hardware certification. See
TESTING.md for evidence and STATUS.md for blockers.

| macOS capability | Windows implementation | Remaining |
| --- | --- | --- |
| Menu-bar app/setup | egui window + tray icon, first-run provider fields, close-to-tray, tray Quit, "Getting started" checklist (key saved, microphone, shortcuts on, first result) | Explorer-restart icon recovery, DPI polish |
| Microphone/default selection | CPAL/WASAPI enumeration by name; bounded mono WAV in memory; stall watchdog; Bluetooth / Hands-Free inputs get a 400 ms warm-up and that audio is dropped | Device-change/route tests, stable device IDs, format matrix, real Bluetooth headset test |
| Hold and toggle shortcuts | `WH_KEYBOARD_LL_HOOK` thread + pure classifier + shared `Session` reducer (hold `Ctrl+Alt+Space`, toggle `Ctrl+Space`); on-screen shortcut recorder (press the keys to fill the field) | Physical-delivery verification across apps |
| Double tap, sided modifiers, per-shortcut cleanup | Unavailable | Full shortcut semantic parity |
| Recording indication/progress/cancel | Always-on-top overlay at the top center of the screen (pulsing dot, elapsed timer, Cancel button, wrapped result message with a Close button that stays until dismissed, no taskbar entry, does not take focus); window status + tray tooltip; Cancel button/menu, 120 s cap for single-result recordings, generation guards | Hardware checks of the overlay across apps, multi-monitor layouts and DPI scales |
| Groq/OpenAI-compatible transcription | Same multipart provider as Linux (model, language, URL-scoped key, timeouts, strict JSON) | Maintainer smoke test with a real key; retries remain manual |
| Silence filtering | Local empty/quiet guard + stock-phrase evidence (shared core) | Full multilingual subtitle-credit catalog |
| Live dictation (chunked) | While a recording runs, the microphone buffer is cut at pauses (1.2–7 s chunks) and each chunk is transcribed and pasted at once, so text arrives while the user speaks; one toggle starts, the next stops; on by default, transcription-only per chunk, Edit Mode excluded | WebSocket streaming adapter; overlapping speech at chunk edges; hardware verification |
| Literal cleanup / exact wording / output language | Shared prompts and pipeline guards from Linux | Multilingual manual evaluation |
| Vocabulary/custom prompt | Settings fields, validated locally | — |
| Edit Mode | Pasted source text + spoken instruction, result retained on failure (as Linux) | Reading selection from other apps (UI Automation) |
| Context-aware cleanup | Optional manually supplied spelling context only; no screenshots, no other-app reads | Opt-in UIA context if ever approved |
| Focused-app insertion | Clipboard + SendInput paste into whichever app has focus (window open in the background or hidden; skipped when Notype itself is focused), default on, previous-clipboard restore-if-unchanged, no retry | Password-field guard, elevated/UIPI targets, verified-write APIs do not exist cross-app on Windows |
| Original-field insertion | Unavailable (same field only while Notype stays hidden/backgrounded) | Cross-window delivery |
| Clipboard preservation | Previous text restored only if clipboard still holds our transcript | Multi-format preservation |
| Pipeline history | Opt-in final-text only (100), shared core; per-entry Copy / Retry / Delete and export to `history-export.txt` next to the settings | — |
| Secure credentials | Windows Credential Manager generic credentials per URL; no plaintext fallback | Locked/unavailable vault manual tests |
| Typewriter typing animation | Result text is revealed at the macOS speed (0.03 s per key) with a blinking type guide, for both single results and live chunks; the paste itself is instant | — |
| Typewriter page window | "Open typewriter" button and tray item open a paper window where the same text types out in Special Elite with a blinking guide; 5 paper tones, 4 ink colours, Copy, Clear and Close | Box of many saved letters, stamps, pressed flowers, night lamp, PNG/Stories export, mini widget |
| Typewriter sounds | Synthesized key click per character and a bell on line breaks, played from memory through PlaySound; on/off checkbox (default on) | Real recorded mechanism sounds, volume control |
| macOS extras (Typewriter letter window, device routing, updater) | Unavailable | Evaluate individually; updater needs a maintainer design |
| Distribution | CI zip artifact + optional Inno Setup script | Clean install/remove verification, signing decision |

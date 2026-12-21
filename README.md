<p align="center">
  <img src="Resources/AppIcon-Source.png" width="128" height="128" alt="Notype icon">
</p>

<h1 align="center">Notype</h1>

<p align="center">
  <b>Stop typing. Start talking.</b><br>
  Fast, private voice dictation for your Mac. Free, no subscription.
</p>

<p align="center">
  <b>⬇ Download:</b> I hope you reposted! As soon as we hit 500 reposts, I'll DM you the download link.<br>
  <sub>Works on all Macs (Apple Silicon + Intel) · <a href="https://notype.so">notype.so</a></sub>
</p>

---

## Overview

Notype is a free Mac dictation app. Hold a key, talk, and clean, punctuated text lands in whatever app you're in. You get fast AI transcription, context-aware cleanup, and voice-driven text editing, with no monthly subscription.

## Quick Start

1. Get the app: I hope you reposted! As soon as we hit 500 reposts, I'll DM you the download link.
2. Get a free Groq API key from [groq.com](https://groq.com/)
3. Hold `Fn` to talk, or tap `Command-Fn` to start and stop dictation, and have whatever you say pasted into the current text field

## Features

- **Custom shortcuts:** Customize both hold-to-talk and toggle dictation shortcuts. If your toggle shortcut extends your hold shortcut, you can start in hold mode and press the extra modifier keys to latch into tap mode without stopping the recording. You can also turn on double-tapping the hold shortcut to lock recording, then press it again to stop. Each shortcut can inherit the global Preserve exact wording setting or override it with exact wording or cleanup. The choice is fixed when recording starts; Output Language and Edit Mode retain their existing behavior.
- **Context-aware cleanup:** Notype can read nearby app context so names, terms, and phrases are spelled correctly when you dictate into email, terminals, docs, and other apps.
- **Original-field insertion (opt in):** Enable **Insert into the original field** in Settings → General → Text insertion to keep dictation tied to its starting field when switching windows. This is off by default and applies to new dictations; otherwise dictation pastes into the currently focused field. Changed or unavailable fields and unconfirmed writes leave the transcript available through Paste Again rather than risking a misplaced or duplicate paste. Paste fallback, or Enter when an editor loses background focus, may briefly activate the original app before restoring your previous focus.
- **Custom vocabulary:** Add names, jargon, and project-specific words that Notype should preserve during cleanup.
- **OpenAI-compatible providers:** Use Groq by default, or configure a custom model and API URL in settings.

## Faster AirPods startup

On macOS 26 or later, select the same supported AirPods for input and output, then enable **Settings → General → Microphone → Keep AirPods mic ready**. This is off by default and requires existing microphone permission. Pause playback briefly so Notype can request a 48 kHz stereo connection. Notype leaves a connection already in use by a call or another utility alone.

Between dictations, Notype keeps the Bluetooth link open with the audio stream disabled. This can increase battery use, affect playback, and cause macOS to show microphone activity. Turning the setting off stops the idle microphone. Notype waits for calls and playback to finish before restoring the Bluetooth mode. Restoration on quit is best effort. A busy headset, a pending Bluetooth switch, or a driver error can prevent Notype from confirming the reset before exit. Unsupported routes still use normal dictation. The optional stereo switch relies on undocumented Bluetooth properties that may change with macOS. See [Airband attribution](ThirdPartyNotices.md).

## Edit Mode

Edit Mode lets you highlight existing text and transform it with a spoken instruction, like "make this shorter" or "turn this into bullets." Enable it in settings, then use your normal dictation shortcut on selected text, or choose Manual mode to require an extra modifier key.

## Privacy

Notype does not operate a server or collect telemetry. It does keep a local Run Log in your macOS Application Support folder, with up to 500 recent runs. Depending on the session, an entry can contain raw and cleaned transcripts, selected text, processing prompts, app and window details, context summaries and screenshots, custom vocabulary, and processing status. The Run Log is visible in Settings and can be cleared there. Do not treat the absence of a Notype server as meaning that no data is retained on your Mac.

Audio transcription and text processing send the required audio, transcript, and any enabled context to the provider configured in Settings. Review that provider's data-handling policy before sending sensitive content.

## Custom Cleanup

If you'd rather keep cleanup more literal and less context-aware, you can paste this simpler prompt into the custom system prompt setting:

<details>
  <summary>Simple post-processing prompt</summary>

  <pre><code>You are a dictation post-processor. You receive raw speech-to-text output and return clean text ready to be typed into an application.

Your job:
- Remove filler words (um, uh, you know, like) unless they carry meaning.
- Fix spelling, grammar, and punctuation errors.
- When the transcript already contains a word that is a close misspelling of a name or term from the context or custom vocabulary, correct the spelling. Never insert names or terms from context that the speaker did not say.
- Preserve the speaker's intent, tone, and meaning exactly.

Output rules:
- Return ONLY the cleaned transcript text, nothing else. So NEVER output words like "Here is the cleaned transcript text:"
- If the transcription is empty, return exactly: EMPTY
- Do not add words, names, or content that are not in the transcription. The context is only for correcting spelling of words already spoken.
- Do not change the meaning of what was said.

Example:
RAW_TRANSCRIPTION: "hey um so i just wanted to like follow up on the meating from yesterday i think we should definately move the dedline to next friday becuz the desine team still needs more time to finish the mock ups and um yeah let me know if that works for you ok thanks"

Then your response would be ONLY the cleaned up text, so here your response is ONLY:
"Hey, I just wanted to follow up on the meeting from yesterday. I think we should definitely move the deadline to next Friday because the design team still needs more time to finish the mockups. Let me know if that works for you. Thanks."</code></pre>
</details>

## Using a Local Model

Notype can use OpenAI-compatible local or self-hosted providers instead of Groq. In settings, configure the API base URL and model IDs for your local LLM provider, such as Ollama, LM Studio, or another OpenAI-compatible server. If your transcription backend uses a different endpoint from your LLM backend, set the transcription API URL separately.

Local models are often slower than hosted providers, especially on cold start, long recordings, or busy hardware.

<details>
  <summary>Configure longer timeouts for local models</summary>

  Notype keeps the default network timeout at 20 seconds, but you can extend it with macOS defaults:

```bash
defaults write so.notype transcription_timeout_seconds -float 120
defaults write so.notype post_processing_timeout_seconds -float 120
defaults write so.notype context_request_timeout_seconds -float 120
```

The timeout keys are:

- `transcription_timeout_seconds`: audio transcription requests
- `post_processing_timeout_seconds`: transcript cleanup and edit mode requests
- `context_request_timeout_seconds`: nearby app context requests

Only positive values are used. Remove a custom timeout to return to the 20-second default:

```bash
defaults delete so.notype transcription_timeout_seconds
defaults delete so.notype post_processing_timeout_seconds
defaults delete so.notype context_request_timeout_seconds
```

</details>

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for how to set up the project, build, test, and submit changes.

## License

Licensed under the MIT license. See [LICENSE](LICENSE) and [ThirdPartyNotices.md](ThirdPartyNotices.md).

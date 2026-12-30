<p>
  <a href="https://notype.io">
    <img alt="notype" src="./assets/readme/banner.jpg" width="900">
  </a>
</p>

# Stop Typing. Start Talking.

[![GitHub stars](https://img.shields.io/github/stars/nishant-Tiwari24/notype?style=flat&color=9fe0cf&labelColor=034F46&logo=github)](https://github.com/nishant-Tiwari24/notype/stargazers)
[![Check](https://github.com/nishant-Tiwari24/notype/actions/workflows/check.yml/badge.svg)](https://github.com/nishant-Tiwari24/notype/actions/workflows/check.yml)
[![macOS](https://img.shields.io/badge/macOS-13%2B-9fe0cf?labelColor=034F46&logo=apple)](#installation-30-second-setup)
[![Linux](https://img.shields.io/badge/Linux-preview-EFEADF?labelColor=034F46&logo=linux&logoColor=white)](./linux/README.md)
[![Windows](https://img.shields.io/badge/Windows-preview-EFEADF?labelColor=034F46&logo=windows&logoColor=white)](./Windows/README.md)
[![License: MIT](https://img.shields.io/badge/license-MIT-9fe0cf?labelColor=034F46)](LICENSE)

Voice dictation for your Mac. Free, open source, no subscription.

**[notype.io](https://notype.io)**: see it in action and get the app.

**Notype** turns your voice into clean, punctuated text in **whatever app you're in**: Slack, Gmail, Cursor, Claude Code, your terminal, your notes. Hold `Fn`, talk, let go. The "um"s are gone, the names are spelled right, and the text is already there.

**Built for** developers, students and anyone whose thoughts move faster than their fingers, who would rather not pay every month to talk to their own laptop.

<p align="center">
  <img src="./assets/readme/typing.gif" alt="A Notype dictation landing on a typewriter-style page: the carriage slides as the words 'Dear June, the launch moves to Friday' appear." width="720">
</p>

Typing is the slowest part of working on a computer. You speak about three times faster than you type, but most dictation either writes down every "uh" you say or charges a monthly fee to clean it up.

Notype is small and honest. It's a native Mac app, not a web wrapper. It uses your own API key, so there is no Notype server. And it works with any OpenAI-compatible model, including one running on your own machine.

## Installation (30-second setup)

### 1. Get the app

<details open>
<summary><strong>macOS</strong> (Apple Silicon + Intel, macOS 13+)</summary>

> ⬇️ **[Download Notype.dmg](https://notype.io/Notype.dmg)** (macOS 13+)

Open `Notype.dmg`, drag Notype into Applications, then right-click it and choose **Open** the first time.

Or build it from source:

```bash
git clone https://github.com/nishant-Tiwari24/notype && cd notype
make run
```

</details>

<details>
<summary><strong>Linux</strong> (development preview, Rust + GTK4)</summary>

> ⬇️ **[Download notype-linux.deb](https://notype.io/notype-linux.deb)** (Ubuntu 24.04+ / Debian 13+)

Built by [@SidhCodez](https://github.com/SidhCodez). Developed on Ubuntu (GNOME, Wayland). Other desktops are not fully tested yet.

**Download:** the `.deb` (Ubuntu 24.04+ / Debian 13+, x86-64) installs with `sudo apt install ./notype-linux.deb`, then run `notype-linux` or open Notype from your app menu. Then do step 3 below.

> **On Wayland:** the global shortcut needs your desktop's GlobalShortcuts portal (recent GNOME and KDE have it). If the shortcut doesn't fire, use the **Record** button. Wayland also blocks apps from typing into other windows, so Notype inserts text only where the app supports accessibility (turn on insertion in Settings); everywhere else, your text is copied so you can paste it with Ctrl+V. Thanks to [@SidhCodez](https://github.com/SidhCodez) for testing this on real hardware.

**Or build it from source:**

**1. Install the build tools** (Ubuntu/Debian):

```bash
sudo apt install build-essential pkg-config libgtk-4-dev libasound2-dev libdbus-1-dev
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh   # Rust, if you don't have it
```

**2. Build and run:**

```bash
git clone https://github.com/nishant-Tiwari24/notype && cd notype/linux
cargo run --locked --release
```

**3. Set it up:** open **Settings**, paste your Groq API key and click **Save**. Then, in **Audio & shortcuts**, pick your microphone and click **Enable** to approve a global shortcut.

Want a `.deb` you can install? See [docs/linux/INSTALLATION.md](./docs/linux/INSTALLATION.md). Known limits are in [docs/linux/STATUS.md](./docs/linux/STATUS.md).

</details>

<details>
<summary><strong>Windows</strong> (development preview, Python)</summary>

> ⬇️ **[Download Notype-Windows.exe](https://github.com/nishant-Tiwari24/notype/releases/download/windows-preview-2026-12-22/Notype-Windows.exe)** (Windows 10/11)

Built by [@kartavyaxdd](https://github.com/kartavyaxdd).

**Download:** run `Notype-Windows.exe`. It's unsigned for now, so if Windows SmartScreen warns you, click **More info → Run anyway**. Then do step 3 below.

**Or build it from source** (needs Windows 10 or 11 and [Python 3.11+](https://www.python.org/downloads/windows/)):

**1. Download and install** (in PowerShell):

```powershell
git clone https://github.com/nishant-Tiwari24/notype; cd notype
python -m venv Windows\.venv
Windows\.venv\Scripts\python.exe -m pip install -r Windows\requirements.txt
```

**2. Run it:**

```powershell
Windows\.venv\Scripts\python.exe Windows\app.py
```

**3. Set it up:** in the **Providers** tab, paste your Groq API key and click **Save settings**. Closing the window keeps Notype running in the system tray.

**Shortcuts:** hold `Ctrl + Shift + Space` to talk, or tap `Ctrl + Alt + Space` to start and stop. Change them in **General**.

Want a single `.exe`? See [Windows/README.md](./Windows/README.md#build-a-portable-executable).

</details>

<details>
<summary><strong>Windows</strong> (development preview, Rust)</summary>

A native Rust implementation is being developed in [windows-notype/](./windows-notype/README.md),
mirroring the Linux port: WASAPI capture, Windows Credential Manager storage, opt-in
hold/toggle global shortcuts, tray operation and opt-in paste insertion. It is
**not a production release** — see [docs/windows-notype/STATUS.md](./docs/windows-notype/STATUS.md)
for implemented features and release blockers.

</details>

### 2. Add a free API key

Get a free key from [Groq](https://console.groq.com/keys) and paste it into Notype's setup window. That's the only account you need.

### 3. Bam, you're ready to go.

```text
Hold  Fn              → talk, let go, it's typed
Tap   Command + Fn    → start a long dictation, tap again to stop
Select text + hold Fn → "make this shorter", and it's rewritten
```

On Windows, hold `Ctrl + Shift + Space` instead. On Linux, use the shortcut you approved in Notype's settings.

## Why Notype Exists

I built Notype to fix the ways typing and dictation get in the way of thinking.

### #1: Your Thoughts Outrun Your Fingers

> "Writing is thinking on paper."
>
> William Zinsser

**The Problem**: You know exactly what you want to say. Then you spend two minutes typing a Slack reply, a commit message or a prompt for your coding agent, and lose the thread halfway through.

**The Fix** is a key you hold:

- **Hold to talk**: hold `Fn`, speak, let go. Text lands in the field you're in, in any app.
- **Tap to toggle**: `Command-Fn` for long dictations, with a recording banner in the notch so you always know it's listening.
- **Custom shortcuts**: change both, double-tap to lock recording, or start in hold mode and add a modifier to latch into toggle mode without stopping.

<img src="./assets/readme/hold-fn.jpg" alt="The Fn key with a HOLD label, and the Notype recording indicator in the Mac notch." width="900">

### #2: Dictation Types What You Said, Not What You Meant

> "The most important thing in communication is hearing what isn't said."
>
> Peter Drucker

**The Problem**: Raw speech-to-text gives you "um so like the meating is on uh friday", with your teammate's name spelled three different ways.

**The Fix** is cleanup that knows where you are:

- **Context-aware cleanup**: Notype reads nearby text in the app you're using, so names, terms and code identifiers come out right in email, terminals and docs.
- **Custom vocabulary**: add names, jargon and project words that should always be kept.
- **Preserve exact wording**: turn cleanup off globally or per shortcut when you want it word for word.
- **Edit Mode**: select any text and say "turn this into bullets" or "make it friendlier". The selection is rewritten in place.

<img src="./assets/readme/everywhere.jpg" alt="The Notype icon connected to chat, email, browser and document apps." width="900">

### #3: Paying Every Month To Talk To Your Own Laptop

> "Beware of little expenses. A small leak will sink a great ship."
>
> Benjamin Franklin

**The Problem**: Good dictation apps cost a monthly subscription, forever, for something your laptop can almost do already.

**The Fix**:

- **Free and open source**: MIT licensed. Read the code, build it yourself, change it.
- **Bring your own provider**: Groq by default (it has a free tier), or any OpenAI-compatible API: OpenAI, a self-hosted server, Ollama or LM Studio.

### #4: Where Did My Voice Go?

> "Arguing that you don't care about the right to privacy because you have nothing to hide is no different than saying you don't care about free speech because you have nothing to say."
>
> Edward Snowden

**The Problem**: Most voice tools send your audio to their servers, and you have no idea what happens to it next.

**The Fix** is no middleman. **There is no Notype server.** Your audio and text go straight from your Mac to the provider *you* configured, and nowhere else. Your API key lives in the macOS Keychain. Point Notype at a local model and nothing leaves your machine at all.

### #5: Somewhere To Just Write

> "Write drunk, edit sober."
>
> Often credited to Ernest Hemingway

**The Problem**: Dictating into a blank chat box doesn't feel like writing.

**The Fix** is the **Typewriter**: a distraction-free writing desk built into Notype, with a sliding carriage, paper and sound. Dictate or type, add headings and tables, and keep your drafts on your Mac.

<img src="./assets/readme/typewriter.jpg" alt="The Notype Typewriter: a letter and a 'Launch week' table on paper, with the carriage underneath." width="900">

### Summary

Talking is the fastest way to get a thought out of your head. Notype makes that thought land as clean text, wherever your cursor is, for free. Go stop typing.

## Reference

### Features

- **Custom shortcuts**: separate hold-to-talk and toggle shortcuts, double-tap to lock, and hold-to-toggle latching. Each shortcut can inherit the global **Preserve exact wording** setting or override it. The choice is fixed when recording starts.
- **Context-aware cleanup**: nearby app context helps names, terms and phrases come out spelled correctly.
- **Original-field insertion** (opt in): **Settings → General → Text insertion → Insert into the original field** keeps a dictation tied to the field where it started, even if you switch windows. If that field changed or can't be confirmed, the transcript stays available through **Paste Again** instead of landing in the wrong place.
- **Custom vocabulary**: words Notype should always keep during cleanup.
- **Edit Mode**: transform selected text with a spoken instruction. Use your normal shortcut, or choose Manual mode to require an extra modifier key.
- **OpenAI-compatible providers**: Groq by default, or any custom model and API URL.

<details>
<summary><strong>Faster AirPods startup</strong> (macOS 26+)</summary>

Select the same supported AirPods for input and output, then enable **Settings → General → Microphone → Keep AirPods mic ready**. This is off by default and requires existing microphone permission. Pause playback briefly so Notype can request a 48 kHz stereo connection. Notype leaves a connection already in use by a call or another utility alone.

Between dictations, Notype keeps the Bluetooth link open with the audio stream disabled. This can increase battery use, affect playback, and cause macOS to show microphone activity. Turning the setting off stops the idle microphone. Notype waits for calls and playback to finish before restoring the Bluetooth mode. Restoration on quit is best effort: a busy headset, a pending Bluetooth switch, or a driver error can prevent Notype from confirming the reset before exit. Unsupported routes still use normal dictation. The optional stereo switch relies on undocumented Bluetooth properties that may change with macOS. See [Airband attribution](ThirdPartyNotices.md).

</details>

<details>
<summary><strong>Using a local model</strong></summary>

In settings, set the API base URL and model IDs for your local OpenAI-compatible server, such as Ollama or LM Studio. If your transcription backend uses a different endpoint from your LLM backend, set the transcription API URL separately.

Local models are often slower than hosted providers, especially on cold start, long recordings, or busy hardware. The default network timeout is 20 seconds. You can extend it:

```bash
defaults write so.notype transcription_timeout_seconds -float 120
defaults write so.notype post_processing_timeout_seconds -float 120
defaults write so.notype context_request_timeout_seconds -float 120
```

- `transcription_timeout_seconds`: audio transcription requests
- `post_processing_timeout_seconds`: transcript cleanup and Edit Mode requests
- `context_request_timeout_seconds`: nearby app context requests

Only positive values are used. Remove a custom timeout to return to the default:

```bash
defaults delete so.notype transcription_timeout_seconds
defaults delete so.notype post_processing_timeout_seconds
defaults delete so.notype context_request_timeout_seconds
```

</details>

<details>
<summary><strong>Custom cleanup prompt</strong> (more literal, less context-aware)</summary>

Paste this into the custom system prompt setting:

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

## Your data

There is no Notype server, no account and no tracking. The only data that leaves your computer is the API call to the transcription and LLM provider you configured. API keys are stored in the macOS Keychain. Settings and the Typewriter's drafts stay on your Mac.

Notype does keep a local Run Log on your Mac, in Application Support, with up to 500 recent runs. Depending on the session, an entry can include the audio recording, raw and cleaned transcripts, selected text, processing prompts, app and window details, context summaries and screenshots, and your custom vocabulary. You can see the Run Log in Settings and clear it there. Audio and text, plus any context you turned on, are sent only to the provider you configured, so check that provider's data policy before dictating anything sensitive.

## Contributing

Notype now runs on three platforms thanks to its contributors:

- [@SidhCodez](https://github.com/SidhCodez): the native Linux client
- [@kartavyaxdd](https://github.com/kartavyaxdd): the Windows client and its notch overlay
- [@rittikraushan](https://github.com/rittikraushan): fixed `<think>` handling, RichEdit text offsets and the mini Typewriter sync in the Windows client
- [@aspire488](https://github.com/aspire488): documented what the local Run Log keeps
- [@Niral-09](https://github.com/Niral-09): fixed shortcuts and text insertion on GNOME Wayland
- [@Ritik-infinity](https://github.com/Ritik-infinity): made the website's mobile menu keyboard and screen-reader friendly
- [@jboiie](https://github.com/jboiie): stopped voice routing from misfiring mid-sentence, kept correct cleanups that drop filler, and routed to more Windows apps
- [@SpanzZzy](https://github.com/SpanzZzy): made the website's mobile menu collapse, scroll and stay in place
- [@Siddardha-CH](https://github.com/Siddardha-CH): brought multilingual subtitle-credit filtering to Linux

Testing the Linux and Windows previews on real machines is especially welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) to set up, build, test and open a pull request.

## Star History

If Notype saved you some typing, a ⭐ helps the next person find it.

<a href="https://star-history.com/#nishant-Tiwari24/notype&Date">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=nishant-Tiwari24/notype&type=Date&theme=dark">
    <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/svg?repos=nishant-Tiwari24/notype&type=Date">
    <img alt="Star History Chart" src="https://api.star-history.com/svg?repos=nishant-Tiwari24/notype&type=Date" width="600">
  </picture>
</a>

## License

[MIT](LICENSE) © Nishant Tiwari. Notype started as a fork of [FreeFlow](https://github.com/zachlatta/freeflow) by Zach Latta. See [ThirdPartyNotices.md](ThirdPartyNotices.md).

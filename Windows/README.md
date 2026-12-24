# Notype for Windows

Notype is a local, free desktop dictation and typewriter app. The Windows port
uses the same provider workflow and the original Notype fonts, icon and green, with its own
[Windows look](DESIGN.md), native Windows shortcuts, microphone capture, UI Automation,
clipboard and notification-area integration.

Working on the Mac or Linux app? [PORTING.md](PORTING.md) maps every new Windows
feature to them, and `python3 Windows/port.py` checks the shared rules anywhere.
See [Windows port coverage](PARITY.md) for the macOS feature mapping, native
Windows equivalents and verification scope.

## Install and run

Use Windows 10 or 11 and Python 3.11 or later with Tcl/Tk and pip enabled.
From the repository root in PowerShell:

```powershell
python -m venv Windows\.venv
Windows\.venv\Scripts\python.exe -m pip install -r Windows\requirements.txt
Windows\.venv\Scripts\python.exe Windows\app.py
```

The first-run setup walks through provider credentials, microphone access,
shortcuts, optional context, Edit Mode, vocabulary, startup, overlay and a test
dictation. Use a [Groq API key](https://console.groq.com/keys) or an OpenAI-compatible
provider of your choice. The window can be closed to keep Notype running in
the notification area, reopened from the tray, or quit entirely.

## Dictation

- **Hold Ctrl+Shift+Space** to talk, then release to insert the result.
- **Tap Ctrl+Alt+Space** to start and stop a longer dictation.
- **Ctrl+Alt+V** sends the most recent successful transcription again. After a
  failed or cancelled dictation it retries that recording instead.
- **Esc** cancels while recording or processing. Other apps get Esc back at once.
- **Ctrl+Shift+Alt+V** swaps the text just inserted with the words you said, and
  back. If the text was changed since, the original is copied instead.

### Nothing you say is lost

A failed or cancelled recording is kept in memory only, for 10 minutes or until you
quit, and can also be retried from the tray menu. If the microphone skips or is
unplugged, Notype transcribes what it heard and says so. Rank your preferred
microphones in General; the next one is used when the first is missing. "We can't
hear you" appears after 3 silent seconds. Dictations may last 20 minutes, with a
warning a minute before the end. A backup speech service in Providers, which may be
a server on this PC, takes over when the main one is down, slow or over its limit.

Change or disable shortcuts in General settings. The shortcut recorder supports
individual modifier sides, modifier-only shortcuts such as Right Ctrl, and the
middle and side mouse buttons, alone or with modifiers. A button used this way
stops doing its usual job, such as Back, while Notype runs. Use
double-tap locking to keep a hold recording running or extend the hold shortcut
into a toggle shortcut. A configurable start delay helps avoid accidental starts.
The recording overlay shows your voice level, elapsed time, processing and whether
the text was inserted. It never takes keyboard focus. Choose Notch (top of the
screen), Pill or Compact (above the taskbar) in Advanced settings. On Windows,
the Fn key is often handled by keyboard firmware, so Windows-visible keys make
better global shortcuts.

Cleanup strength is None (your exact words, no AI request unless you translate),
Light (the default), Medium (tighter) or High (may restructure to be brief). It can
differ per shortcut and per kind of app. Notype can use context for names and
technical words, translate into a selected language, apply custom
vocabulary and cleanup prompts, route speech to running apps,
and submit with a spoken “press enter” when enabled. Automatic Edit Mode
transforms highlighted text with a spoken instruction. Manual Edit Mode uses
an additional modifier. Failed edits leave the original selection intact.

The Words page holds three searchable lists. Names and terms teach spellings. Snippets
turn a few spoken words into a longer text, alone or inside a sentence, inserted
exactly and never sent for cleanup. In a terminal, a snippet with line breaks works
only when said alone. Rewrites change selected text with a shortcut and show what
changed, with Undo; add a shortcut to Tighten, Fix grammar only, Turn into a clear AI
prompt, or your own. Words and snippets can be imported from CSV or text.

In Prompts, pick a style (Formal, Relaxed, Very relaxed or your own words) for work
chat, personal chat, email, code, AI apps and everything else, and put any app or
website in a group. Prompts dictated to AI apps keep every requirement and number. A
browser tab is recognized by its title, so a chat titled only with its topic is not.

Pick the languages you speak in General. With several, the service detects each one,
and is asked once more if it hears a language you did not pick. With nearby text on,
file names said in a code editor, such as "app dot py", become the names on screen.

Format by meaning lays out spoken lists, paragraphs, times and amounts. It is
off in terminals and with Unicode typing, where line breaks are unsafe. Learn
from my corrections (off by default, in Voice Profile) adds spellings you fix in
newly inserted text to your words: capitalized words after one fix, others
after two. The recording overlay shows each new word as it is added.

Voice Profile (off by default) shows your most used words, speaking pace, busiest
hour, and the spellings learned from your corrections.

## Providers and input

The default speech model is `whisper-large-v3`, and the default cleanup model
is `openai/gpt-oss-20b` on Groq. Configure speech and cleanup endpoints, models,
keys and languages independently, including local OpenAI-compatible providers.
Remote endpoints require HTTPS. A speech key is reused only if the endpoint
matches. Optional realtime streaming uses the provider's transcription socket
and retains a local audio buffer for file-transcription fallback. A configured
fallback cleanup model handles model failures and rate-limit cooldowns.
The configurable upload limit defaults to 24 MB to fit Groq file uploads; longer
recordings are sent in parts, split at pauses.

Windows UI Automation can capture limited nearby text, and the optional vision
context setting sends an active-window screenshot to the configured vision
model. Desktop screenshot fallback has a separate opt-in. Custom context and
cleanup prompts can be tested explicitly in the Prompt test dialog.

The automatic insertion path uses Unicode input or clipboard paste as appropriate.
Preserve clipboard copies what you had, such as text, pictures and files, and puts it back, unless
the user copied something else in the meantime. Windows clipboard-history
participation is separately configurable. Original-field insertion verifies the
field and text state, uses undoable background writes for supported Win32 edit
controls, or safely reactivates and rechecks UI Automation controls before
input. A changed, protected, inaccessible or uncertain field leaves the result
available through Paste Again. Elevated applications may need manual copying.

## Typewriter

The Letters page keeps a local library of paper letters, each with a 3,000-glyph
limit. Speak into a letter to compose prose, headings, tables and diagrams: say
“draw a flowchart of…” or “make a table of…” and it is sketched on the page. Use
strike-through or erase correction, paper formats and tones, ink, ribbon, scale,
margins, stamps and flowers. The desk includes a typewriter machine, sound and
bell controls, lamp settings, a floating quick-letter widget, search and Recently
Deleted. Letters autosave locally, and can be copied, backed up, restored,
imported from a Mac Typewriter JSON backup, and exported to text, PDFs and
paper or story images.

Notype never types into a window you moved to while it was working. It holds the
text and shows "You switched windows"; Paste Again inserts it where you are now.

Ask Notype (Ctrl+Shift+Alt+Space) takes a spoken request: "reply that I'll be
late", "turn this into a table", or "find what I said about the budget". Select
text first to work on it. A draft appears for you to edit, insert or discard.
Notype never sends anything itself. Find searches your run log.

Changes of mind are resolved as you speak: "Tuesday, no wait, Thursday" becomes
"Thursday", and "scratch that" removes the last statement. Write Hindi in English
letters keeps mixed speech as "kal milte hain".

## Compare with another app

`python Windows\bench.py script` prints 20 invented phrases, and `score` compares two
apps' results. Notype writes its own times, never words, only while the
`NOTYPE_BENCH_TIMES` variable names a file.

## Privacy and local storage

- A failed or cancelled recording is held in memory for at most 10 minutes and never written to disk.
- Without a backup speech service, Groq's other Whisper model takes over when yours is over its limit or
  down. It is the same service and the same key.
- The backup speech service receives your audio only if you set one up. Each key goes only to its own address.

- API keys are stored in Windows Credential Manager so they survive a restart. Turn off
  "Remember API keys" in Providers and save settings to keep them for the session only.
- Recorded shortcuts are saved as soon as you choose Use shortcut.
- Audio goes directly to the configured speech provider; enabled cleanup and
  context go directly to the configured text provider.
- The microphone is kept open but switched off between recordings, so it starts at once. While it is
  off it delivers no sound, and Windows counts it as inactive. The warm-microphone option goes further:
  it leaves the microphone running and discards what it hears, which may affect Bluetooth playback
  and battery life.
- With a hold shortcut made only of modifiers, recording begins as soon as they are down. If another key
  follows within a moment, as in a Windows shortcut, that sound is dropped and nothing is sent.
- Automatic insertion pastes and then puts your own clipboard back. The copy of your
  clipboard stays in memory for that moment. If it cannot be copied, the text is typed instead. So is text
  for terminals other than Windows Terminal, console windows and Git Bash, or of 5,000 letters and more in any terminal.
- Dictations over about 15 seconds are sent in parts at pauses while you are still
  speaking. Optional screenshot context is also sent while you speak. Cancelling
  a recording cannot recall parts already sent.
- Learning from corrections is off by default. When turned on, it reads the field you dictated into for up to 90 seconds,
  or until you leave it. The text stays in memory; only the corrected spelling is
  saved, and it is sent to your providers with the rest of your vocabulary.
- About you, in Voice Profile, is sent with each dictation to your cleanup provider. It is empty until you
  write something. Ask Notype sends your request and any selected text to the same provider.
- The voice profile is off by default. When turned on, it stores word counts, totals and learned spellings, never
  sentences or audio. It is encrypted for your Windows user (DPAPI) and never sent
  anywhere. Clear profile deletes it, and turning it off offers to.
- Dictation history stays in memory by default. Optional saved Run log entries use
  Windows user encryption (DPAPI) at `%LOCALAPPDATA%\Notype`. Audio and captured
  context are retained only when independently enabled. Older retained audio and
  screenshots are trimmed to bound storage. Run log supports raw/result copying,
  playback, retry, individual deletion and clearing all history. Turning saving or
  retention off offers to delete what was already stored.
- User-authored Typewriter letters are locally autosaved. Preferences, user-entered
  prompts and vocabulary live under `%LOCALAPPDATA%\Notype`.
- The optional playback-mute setting restores the audio state Notype changed when
  dictation ends. Launch at login is an opt-in current-user startup registration.

The Windows client uses the OS-supported microphone stream for low-latency
warmup. Apple's proprietary AirPods mode switch is macOS-specific. Windows
update checks use the official GitHub release metadata. Automatic installation
requires an official Windows release asset, checksum and matching valid Windows
publisher signature. Development binaries are unsigned.

## Build a portable executable

```powershell
Windows\.venv\Scripts\python.exe -m pip install pyinstaller
./Windows/build.ps1 -Python (Resolve-Path Windows\.venv\Scripts\python.exe).Path -SelfTest
```

Open `Windows\dist\Notype-Windows.exe`. The build includes the original Notype
assets, dependency license metadata, and a synthetic self-test. To run the
self-test directly, use `Notype-Windows.exe --self-test` from a terminal.

Install the built executable for the current Windows user, with a Start Menu
shortcut and optional desktop shortcut:

```powershell
./Windows/install.ps1 -DesktopShortcut
```

## Verification

```powershell
Windows\.venv\Scripts\python.exe -m unittest discover -s Windows -p 'test_*.py'
Windows\.venv\Scripts\python.exe Windows\app.py --self-test
```

The tests use synthetic provider payloads, a loopback HTTP provider, a fake
realtime socket, encrypted synthetic run history, and a hidden native Windows
edit control. Manual Windows testing with microphone access and a test provider
key should cover:

- Hold, toggle, double-tap lock, modifier-only shortcuts, paste again and manual
  Edit Mode in Notepad, a browser form and an Electron editor.
- Audio permissions, microphone selection, warmup, recording overlay, mute,
  realtime fallback, custom providers, exact wording and language.
- Voice macros, original-field background insertion and focus restoration,
  changed-selection handling, clipboard restoration, password controls and an
  explicitly enabled submit command.
- Optional screenshot context, credential storage, Run log retention/retries,
  Typewriter dictation and import/export, startup and update verification.

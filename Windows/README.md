# Notype for Windows

Notype is a free, serverless voice dictation desktop app. The Windows client
implements the core workflow using Windows microphone capture, global shortcuts,
UI Automation, native Unicode text input and the Windows notification area.

## Install from source

Use Windows 10 or 11 and Python 3.11 or later with Tcl/Tk and pip enabled. From
the repository root in PowerShell:

```powershell
python -m venv Windows\.venv
Windows\.venv\Scripts\python.exe -m pip install -r Windows\requirements.txt
Windows\.venv\Scripts\python.exe Windows\app.py
```

Enter a [Groq API key](https://console.groq.com/keys) under Providers, or configure
your preferred OpenAI-compatible providers, and save your settings. You can
also set `GROQ_API_KEY` before launching. Close the window to keep Notype running
in the notification area. Its tray menu can reopen or quit the app.

## Dictation

- **Hold Ctrl+Shift+Space** to talk and release to insert the result.
- **Tap Ctrl+Alt+Space** to start and stop a longer dictation.
- **Ctrl+Alt+V** to send the latest transcript again.

Customize each shortcut in General settings. Enable double-tap locking to
start holding, release and press the hold shortcut again within 260 ms to keep
recording. A toggle shortcut can also lock a hold recording. Each recording
stops after a maximum of two minutes. The notification-area icon indicates
recording or processing, and the Dictation tab retains the latest result and a
history of up to twenty transcripts for the current session.

## Cleanup, editing and privacy

Notype defaults to Groq `whisper-large-v3` for speech recognition and
`openai/gpt-oss-20b` for text cleanup. Configure model names and endpoint URLs
independently, including local OpenAI-compatible servers. Remote endpoints
require HTTPS. The speech key is reused for cleanup only if the endpoints match.

- Preserve exact wording globally or per shortcut, set an output language,
  maintain a vocabulary, or save your own cleanup system prompt.
- Enable context-aware cleanup to include a limited amount of nearby focused
  text through Windows UI Automation. Context capture is off by default.
- Enable Edit Mode to select text, dictate an editing instruction, and replace
  the selection. The replacement is only sent if the original control and
  selected text can still be identified.
- Enable original-field insertion to keep a dictation attached to its starting
  field. Supported Win32 edit controls can receive a verified, undoable write
  in the background without changing focus. Other controls are guarded against
  changed focus or content, with Paste Again available if insertion cannot be
  confirmed. The default is insertion into the currently focused field.
- Select your microphone and optionally remember credentials in Windows
  Credential Manager. Audio is kept in memory and sent to the speech provider.
  Text-processing inputs go to the cleanup provider only when needed. No audio,
  transcript history, or context is written to disk by the client. Preferences
  and user-entered vocabulary and prompts are stored locally under `%LOCALAPPDATA%\Notype`.

Windows Unicode input does not change the clipboard. Multiline text is inserted
through supported native edit controls or made available to copy manually,
avoiding accidental command submission. Copy explicitly from the app if a
control does not accept injected input. Password controls identified by
UI Automation are excluded. Elevated applications may require manual copying.
The Writing desk supports dictation and selection editing within a local text
document, undo and explicit UTF-8 file import/export. Its full Mac Typewriter
experience, AirPods connection optimization, and updater are still in development
for Windows. The Windows client does not alter Bluetooth connection state or
system permissions.

## Build a portable executable

```powershell
Windows\.venv\Scripts\python.exe -m pip install pyinstaller
Push-Location Windows
.venv\Scripts\python.exe -m PyInstaller --noconfirm --onefile --windowed --exclude-module numpy --name Notype-Windows --icon ../Resources/AppIcon-Source.png app.py
Pop-Location
```

Open `Windows\dist\Notype-Windows.exe`. This is an unsigned development build.

## Verification

```powershell
Windows\.venv\Scripts\python.exe -m unittest discover -s Windows -p 'test_*.py'
```

Manual test on Windows with microphone access and a test provider key:

- Dictate a synthetic sentence in Notepad with hold and toggle shortcuts.
  Check that text is inserted once without changing the clipboard.
- Verify custom shortcuts, double-tap lock, hold-to-toggle, Paste Again,
  exact wording overrides, language, vocabulary and a local provider.
- Enable original-field insertion and move focus while a request runs; verify
  a supported unchanged native edit control receives the result, and fallback
  controls keep it available without an unexpected write.
- Select a synthetic sentence, enable Edit Mode and dictate an editing
  instruction. Change the selection during a second edit and verify that it is
  not replaced unexpectedly. Verify the same flow in a password control.
- Enable and disable context capture and credential storage. Confirm an invalid
  API key displays a safe error, clearing stored credentials works, and quitting
  during a recording stops capture. Try a conflicting shortcut and check the UI.

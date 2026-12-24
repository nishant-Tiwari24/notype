# Windows installation (development)

Notype for Windows is not a signed production release yet. You need a
current stable Rust toolchain.

## Build from source

```powershell
git clone https://github.com/nishant-Tiwari24/notype.git
cd notype\windows
cargo build --release
.\target\release\notype-windows.exe
```

First build needs network access to crates.io. No administrator rights and
no global shortcut registration happen at build or startup.

## Package a distributable zip

```powershell
.\packaging\build-installer.ps1
# produces dist\notype-windows-x64.zip containing the .exe and README
```

With [Inno Setup](https://jrsoftware.org/isinfo.php) installed
(`iscc` on PATH), the same script also builds
`dist\NotypeWindowsSetup.exe` from `packaging\notype-windows.iss`
(per-user install, no admin prompt). The binary is unsigned: Windows
SmartScreen may warn on first run — choose *More info → Run anyway* only
if you built or audited the binary yourself. CI artifacts from the
`windows-check` workflow are likewise unsigned.

## Run

1. Launch `notype-windows.exe`. The tray icon appears; the window opens.
2. Configure provider URLs/models and API keys, then **Save settings**.
   Keys go to Windows Credential Manager (target
   `so.notype.windows/<provider URL>`); settings go to
   `%APPDATA%\notype\config.json`.
3. Allow microphone access when Windows prompts (Settings → Privacy &
   security → Microphone). Notype never opens the mic until you press
   Record or use an enabled shortcut.
4. Optionally enable global shortcuts (`Ctrl+Alt+Space` hold,
   `Ctrl+Space` toggle). Live dictation is on by default: one toggle starts
   a session, and text is pasted at each pause while you speak. Automatic
   paste is on by default: put
   the cursor in any text field in any app, use the shortcut, and the text
   is pasted there when dictation ends.

Closing the window hides it to the tray by default. Use the tray menu's
**Quit Notype** to exit fully (releases capture and the keyboard hook).

## Uninstall / data removal

- Delete the `.exe` (and the install folder if using the Inno setup).
- Remove `%APPDATA%\notype` (settings + optional history).
- Remove saved keys: **Delete saved API keys** in the app, or delete the
  `so.notype.windows/...` entries in Credential Manager
  (Control Panel → User Accounts → Credential Manager → Windows Credentials).
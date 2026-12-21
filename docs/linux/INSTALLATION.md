# Installation and packaging

This build adds close-to-background, recording banners and opt-in accessibility
insertion. Quit an older running build before launching the replacement; closing
its window may only hide it. In Settings enable automatic insertion and Save, then
enable shortcuts under Audio & shortcuts. Focus a supported destination field before
dictating; keep focus/text/caret unchanged until completion. Brave compatibility
and physical GNOME shortcut delivery remain unverified. Use Copy when delivery is
unavailable; check the target first when a write is reported as unconfirmed.

No Linux release has been published. Current packages are local development
artifacts for the build-host distribution, not portable release downloads.
Initial target is x86_64 Ubuntu/Debian. The practical order is Debian package,
AppImage after an older-baseline build/dependency audit, then Flatpak once portal
and sandbox behavior is tested.

## Debian package

From `linux/`, with development prerequisites installed:

```sh
cargo build --locked --release
export SOURCE_DATE_EPOCH=$(git log -1 --format=%ct)
python3 packaging/deb.py
```

Requires Python >=3.11, dpkg-dev and xz-utils. The builder stages files in a private
temporary directory, derives runtime dependencies with dpkg-shlibdeps, sets
archive ownership to root without root privileges and fixes timestamps. It has
no installation, service, permission, signing, tagging or publication steps.
Repeat packaging from the same binary/epoch should produce identical archives;
reproducing the Rust compiler output across machines is a separate release task.

For a development/debug binary use `--binary target/debug/notype-linux`.
Never distribute that as an optimized release. Files include desktop entry,
AppStream metadata, existing Notype icon and license. No user configuration or
credentials are packaged. Do not bundle glibc, desktop libraries or audio servers.

Manual installation/removal (not executed automatically):

```sh
sudo apt install ./dist/notype-linux_0.1.0_amd64.deb
notype-linux
sudo apt remove notype-linux
```

Launch from the desktop menu or `notype-linux`. Removal preserves user settings,
history and keyring entries. Use Clear history and Delete keys before removing if
wanted; then remove only the Notype XDG directories you intentionally want gone.
There is no autostart entry or system service.

## Development launcher used for host validation

The maintainer approved installing only a development desktop entry and icon under
`~/.local/share/applications/so.notype.linux.desktop` and
`~/.local/share/icons/hicolor/1024x1024/apps/so.notype.linux.png`. The entry launches
this checkout's `linux/target/debug/notype-linux`; it is not a Debian package
installation and becomes invalid if the checkout moves. These exact two files may
be removed to uninstall that development launcher. No user data or credentials
are stored in them. A future system package installation should remove that
development entry so it does not shadow the packaged launcher.

GNOME requires the matching desktop identity for shortcut approval. Running a
bare development executable without the entry can fail even when GlobalShortcuts
is advertised. Approval preferences can persist after the shortcut session ends;
manage them explicitly through the desktop's shortcut settings.

## AppImage and Flatpak

Not implemented in this stage. A launcher-only AppDir would not provide broad
compatibility: GTK loaders, GLib, graphics drivers, GSettings and libc baseline
need a tested bundling policy. Flatpak also needs microphone, Secret Service,
portal session and clipboard validation. No manifest is presented as working and
no broad Linux support is claimed.

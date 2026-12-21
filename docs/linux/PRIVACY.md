# Privacy and data boundaries

There is no Notype server, telemetry, analytics, crash upload or automatic updater.
Starting the app opens no microphone, reads no API key and sends no provider call.
Microphone capture starts only from Record or a shortcut the user enables.

On Stop, in-memory mono WAV audio, model and optional spoken language are sent to
the configured transcription URL. Cleanup sends the transcript, default/custom
instructions, vocabulary and output language to the configured cleanup URL. Edit
Mode adds the source text explicitly pasted into Notype. Optional spelling context
is also explicitly entered. No screen, selected text, window title or application
metadata is sent to providers. Output is untrusted text, never markup or executable code.

Automatic insertion is a separate, default-off opt-in. It subscribes to AT-SPI
focus state notifications. At recording start and delivery it reads the focused
field's text (up to 32 KB), caret, selection count, role and states for local change
detection. It skips Notype's own fields, password-role fields, selections, read-only
and unavailable fields. No names, window titles, screenshots or clipboard content
are read. The field snapshot is not used for AI context, persisted, or uploaded.
Owned snapshots/read-back buffers are zeroized on release; complete memory erasure
across D-Bus/GTK/allocator buffers cannot be guaranteed.

Insertion targets the same AT-SPI object and active ancestor window, validates
unchanged text/caret/focus, writes once, and compares the result. AT-SPI has no atomic
compare-and-insert transaction: an application may change between validation and
the write, and a timed-out write may still complete. Such results are unconfirmed,
retained, and never automatically retried. Check the destination before Copy.
No root access, input device access, key simulation or automatic clipboard changes.

Exact wording with no translation or edit source bypasses cleanup. Empty audio
and empty transcription skip subsequent calls. No automatic request retry. Cancel
discards late provider results but cannot retract a request already received by a provider
or an accessibility write already sent. A completed/ambiguous insertion after Cancel
still retains its result and explicitly reports the outcome.
A cancellation observed after transcription prevents starting cleanup, and later
credential lookups are also skipped. An already-running blocking request or keyring
unlock cannot be forcibly interrupted. Providers have their own retention policies.

Settings: `$XDG_CONFIG_HOME/notype/settings.json` (default
`~/.config/notype/settings.json`). Includes provider URLs, vocabulary and custom
preferences, **never API keys**. Credentials live in the session's Secret Service
under service `so.notype.linux`, account = exact saved provider base URL. A missing
key is allowed for unauthenticated local providers; unavailable/locked Secret
Service reports an error. Keys can be deleted explicitly. Changing URLs leaves old
entries in the keyring; delete them through its manager if no longer needed.
The maintained explicit Secret Service adapter retains the previous `service`,
`username` and `target=default` search attributes. Conflicting new keys for an
identical provider URL are rejected before writing either key. Saves and deletions
are serialized with dictation; cross-system settings/keyring writes remain
non-transactional and partial failures are reported.

History: `$XDG_DATA_HOME/notype/history.json` (default
`~/.local/share/notype/history.json`). Off by default, at most 100 final texts, no
audio, source selection, prompt, context or raw transcript. Enabling is an explicit
opt-in. Disabling stops new saves; Clear removes entries. History is unencrypted
local data protected by filesystem access. Backups and snapshots may retain copies.
Directories are created 0700; atomic files are 0600 and synchronized. Invalid data
is not silently deleted. No recording temporary files, cache or diagnostic logs.
Settings are bounded to 512 KiB serialized; history to 20 MB serialized (at most
100 entries of 32,000 bytes each). The larger serialized limit accommodates JSON
escaping, not additional transcript retention.

Raw and final results remain in memory for recovery until replaced or the process
exits. Closing the window now hides it by default; Quit terminates the app and clears
in-memory results. Generic status notifications contain no dictated text. Tray and
notification actions can start/stop/cancel dictation; no audio starts on launch or close.
Explicit Copy replaces the clipboard. Clipboard managers and the destination
application may retain content. Keep the app open until pasting; clipboard offered
does not imply successful insertion. No global clipboard reads/restoration occur.

Provider redirects are rejected to avoid credential/content relocation. Remote HTTP,
embedded URL credentials, query strings and fragments are rejected. Loopback HTTP
is allowed explicitly for local services. Provider errors expose status codes and
generic categories, never bodies, URLs, keys, audio or user text. No diagnostic
logger is installed. Secret strings use zeroizing wrappers where owned; full memory
zeroization across GTK, HTTP libraries and OS buffers is not guaranteed.

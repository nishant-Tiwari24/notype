# Windows privacy

Same model as the macOS and Linux apps: **there is no Notype server.**

- Audio leaves the PC only in the transcription request to the provider
  URL *you* configure (Groq by default, or your OpenAI-compatible/local
  endpoint). Cleanup prompts (transcript, optional pasted Edit source,
  optional spelling context you typed yourself, vocabulary) go only to
  your configured cleanup provider. HTTPS is required everywhere except
  explicit loopback HTTP for local models.
- API keys are stored only in Windows Credential Manager, scoped to the
  exact provider URL (`so.notype.windows/<url>`). They are never written
  to `config.json`, logs, or the history file, and changing a provider URL
  never forwards the old key to the new host.
- Settings (`%APPDATA%\notype\config.json`) contain provider URLs/models
  and preferences only. Optional history (`history.json`, off by default)
  stores final text only — no audio, prompts, selected text or context.
- The keyboard hook sees key-down/key-up events system-wide while enabled.
  It classifies only the two configured combinations, queues nothing about
  other keys, types nothing, and logs nothing. Disable shortcuts in the
  app to uninstall the hook; quitting the app also removes it.
- Automatic paste reads and restores the clipboard text (in memory only,
  never persisted or logged) around the paste. Explicit Copy replaces the
  clipboard contents by design. Clipboard managers may retain copies —
  that is your clipboard manager's behaviour, not Notype's.
- No screenshots, no reading of other apps' text, no telemetry, no crash
  reporting, no update polling in v1.
- Treat provider responses and clipboard contents as untrusted input;
  pipeline guards reject suspicious cleanup output and keep raw text.

"""Local preferences and opt-in Windows Credential Manager storage."""

from dataclasses import asdict, dataclass, field, fields
import json
import os
import re
from pathlib import Path

from languages import listed
from prompts import REWRITES
from provider import BASE_URL, CLEANUP_MODEL, TRANSCRIPTION_MODEL, validate_url
from routing import PLACES, parse_macros

DIRECTORY = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Notype"
FILE = DIRECTORY / "settings.json"


LEVELS = ("None", "Light", "Medium", "High")
OLD_LEVELS = {"Exact wording": "None", "Cleanup": "Light"}


@dataclass
class Settings:
    transcription_url: str = BASE_URL
    transcription_model: str = TRANSCRIPTION_MODEL
    backup_url: str = ""
    backup_model: str = TRANSCRIPTION_MODEL
    cloudflare_account: str = ""
    cleanup_url: str = BASE_URL
    cleanup_model: str = CLEANUP_MODEL
    hold: str = "Ctrl+Shift+Space"
    toggle: str = "Ctrl+Alt+Space"
    paste: str = "Ctrl+Alt+V"
    hold_cleanup: str = "Global"
    toggle_cleanup: str = "Global"
    exact: bool = False  # Before cleanup_level existed. Kept in step with it, so an older build still understands the file.
    cleanup_level: str = "Light"
    double_tap: bool = False
    original_field: bool = False
    context: bool = False
    edit_mode: bool = False
    vocabulary: str = ""
    language: str = ""
    prompt: str = ""
    microphone: str = "Default"
    remember_keys: bool = True
    voice_routing: bool = True
    press_enter: bool = False
    macros: str = ""
    transcription_language: str = ""  # The only language, kept in step with the list below so an older build still reads it.
    languages: str = ""  # Codes such as "en, hi", most important first. Empty means any language.
    fallback_model: str = "qwen/qwen3.8-27b"
    instruction_guard: bool = True
    edit_style: str = "Automatic"
    edit_modifier: str = "Win"
    start_delay: int = 0
    warm_microphone: bool = False
    mute_audio: bool = False
    alert_sounds: bool = True
    alert_volume: int = 60
    show_overlay: bool = True
    overlay_style: str = "Notch"
    overlay_display: str = "Active display"
    show_timer: bool = True
    live_words: str = "Off"  # The service that hears the recording while it is made, only to show the words.
    live_service: str = ""  # The one to return to when the switch on Home is turned on again.
    realtime_streaming: bool = False
    realtime_model: str = "gpt-4o-mini-transcribe"
    vision_context: bool = False
    desktop_fallback: bool = False
    context_dimension: int = 1280
    context_model: str = "qwen/qwen3.8-27b"
    context_prompt: str = ""
    save_history: bool = False
    retain_audio: bool = False
    retain_context: bool = False
    history_limit: int = 30
    launch_at_login: bool = False
    completed_setup: bool = False
    insertion_method: str = "Automatic"
    preserve_clipboard: bool = True
    clipboard_history: bool = False
    smart_format: bool = True
    learn_corrections: bool = False
    voice_profile: bool = False
    match_tone: bool = True
    strong_prompts: bool = True  # Turn a loosely spoken request to an AI into a prompt an expert would write.
    detect_calls: bool = True  # Offer to take notes when a calling app starts to use the microphone.
    calls_ignored: str = ""  # Calling apps that are never asked about, separated by commas
    remind_minutes: int = 30  # Before a meeting in the calendar. 0 is never.
    calendar: str = ""  # How the calendar is read: "link", "google" or not at all. The secret for it is in Credential Manager.
    styles: dict = field(default_factory=dict)  # Place to a style name or the user's own words. A missing place uses Notype's default.
    place_levels: dict = field(default_factory=dict)  # Place to a cleanup strength
    rewrites: list = field(default_factory=lambda: [dict(name=name, instruction=text, shortcut="") for name, text in REWRITES])
    app_groups: dict = field(default_factory=dict)  # App, or words in a browser tab's title, to a place
    roman_script: bool = False
    about: str = ""
    ask: str = "Ctrl+Shift+Alt+Space"
    undo: str = "Ctrl+Shift+Alt+V"
    auto_update_checks: bool = True
    max_audio_mb: int = 24
    max_minutes: int = 20
    prompt_modified: str = ""
    context_prompt_modified: str = ""

    def validate(self):
        self.exact = self.cleanup_level == "None"
        self.transcription_url = validate_url(self.transcription_url)
        self.cleanup_url = validate_url(self.cleanup_url)
        self.backup_url = validate_url(self.backup_url) if self.backup_url.strip() else ""
        for model in (self.transcription_model, self.cleanup_model, *[self.backup_model] * bool(self.backup_url)):
            if not model.strip() or "\r" in model or "\n" in model:
                raise ValueError("Enter a valid model name for each provider.")
        self.cloudflare_account = self.cloudflare_account.strip()
        if self.cloudflare_account and not re.fullmatch(r"[0-9a-fA-F]{32}", self.cloudflare_account):
            raise ValueError("The Cloudflare account ID is 32 letters and digits.")
        parse_macros(self.macros)
        names = [item["name"].casefold() for item in self.rewrites]
        if not all(item["name"].strip() and item["instruction"].strip() for item in self.rewrites):
            raise ValueError("Each rewrite needs a name and an instruction.")
        if len(set(names)) < len(names):
            raise ValueError("Two rewrites cannot have the same name.")
        spoken = listed(self.languages)
        if any(not code.isascii() or not code.isalpha() or len(code) not in (2, 3) for code in spoken):
            raise ValueError("Use a two- or three-letter spoken language code.")
        self.transcription_language = spoken[0] if len(spoken) == 1 else ""
        if not 0 <= self.start_delay <= 500:
            raise ValueError("The shortcut start delay must be between 0 and 500 milliseconds.")
        if not 0 <= self.remind_minutes <= 120:
            raise ValueError("Meeting reminders come between 0 and 120 minutes before.")
        if not 0 <= self.alert_volume <= 100:
            raise ValueError("Alert volume must be between 0 and 100 percent.")
        if not 480 <= self.context_dimension <= 2048:
            raise ValueError("Context image size must be between 480 and 2048 pixels.")
        if self.vision_context and not self.context_model.strip():
            raise ValueError("Enter a vision-capable model for screenshot context.")
        if self.realtime_streaming and not self.realtime_model.strip():
            raise ValueError("Enter a realtime transcription model.")
        if not 5 <= self.history_limit <= 100:
            raise ValueError("Run history must retain between 5 and 100 entries.")
        if not 1 <= self.max_minutes <= 60:
            raise ValueError("The longest recording must be between 1 and 60 minutes.")
        if not 1 <= self.max_audio_mb <= 100:
            raise ValueError("The audio upload limit must be between 1 and 100 megabytes.")

    @classmethod
    def load(cls):
        try:
            data = json.loads(FILE.read_text(encoding="utf-8"))
            defaults = cls()
            for item in fields(cls):
                value = data.get(item.name)
                if isinstance(value, type(getattr(defaults, item.name))):
                    setattr(defaults, item.name, value)
            if "languages" not in data:
                defaults.languages = defaults.transcription_language
            if "cleanup_level" not in data and defaults.exact:
                defaults.cleanup_level = "None"
            if defaults.cleanup_level not in LEVELS:
                defaults.cleanup_level = "Light"
            defaults.styles = {place: str(style) for place, style in defaults.styles.items() if place in PLACES}
            defaults.place_levels = {place: level for place, level in defaults.place_levels.items() if place in PLACES and level in LEVELS}
            defaults.app_groups = {name: place for name, place in defaults.app_groups.items() if name.strip() and str(place) in PLACES}
            defaults.rewrites = [{key: item.get(key, "") for key in ("name", "instruction", "shortcut")} for item in defaults.rewrites
                                 if isinstance(item, dict) and all(isinstance(value, str) for value in item.values())
                                 and item.get("name", "").strip() and item.get("instruction", "").strip()]
            for name in ("hold_cleanup", "toggle_cleanup"):
                value = getattr(defaults, name)
                setattr(defaults, name, OLD_LEVELS.get(value, value))
            return defaults
        except (OSError, ValueError, AttributeError):
            return cls()

    def save(self):
        DIRECTORY.mkdir(parents=True, exist_ok=True)
        temporary = FILE.with_suffix(".tmp")
        temporary.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        temporary.replace(FILE)


def credential_store():
    import win32timezone  # noqa: F401 - pywin32 loads it to read a saved credential; this makes PyInstaller bundle it.
    from keyring.backends.Windows import WinVaultKeyring
    return WinVaultKeyring()


KEYS = ("transcription", "cleanup", "backup", "cloudflare", "google")


def load_keys(settings):
    keys = [os.environ.get("GROQ_API_KEY", ""), *[""] * (len(KEYS) - 1)]
    if settings.remember_keys:
        vault = credential_store()
        for index, name in enumerate(KEYS):
            keys[index] = vault.get_password("Notype Windows", name) or keys[index]
    return keys


def save_keys(remember, keys):
    vault = credential_store()
    from keyring.errors import PasswordDeleteError
    for name, key in zip(KEYS, keys):
        if remember and key:
            vault.set_password("Notype Windows", name, key)
        else:
            try:
                vault.delete_password("Notype Windows", name)
            except PasswordDeleteError:
                pass


def load_secret(name):
    return credential_store().get_password("Notype Windows", name) or ""


def save_secret(name, value):
    credential_store().set_password("Notype Windows", name, value)


def forget_secret(name):
    from keyring.errors import PasswordDeleteError
    try:
        credential_store().delete_password("Notype Windows", name)
    except PasswordDeleteError:
        pass

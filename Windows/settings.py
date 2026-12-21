"""Local preferences and opt-in Windows Credential Manager storage."""

from dataclasses import asdict, dataclass, fields
import json
import os
from pathlib import Path

from provider import BASE_URL, CLEANUP_MODEL, TRANSCRIPTION_MODEL, validate_url

DIRECTORY = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Notype"
FILE = DIRECTORY / "settings.json"


@dataclass
class Settings:
    transcription_url: str = BASE_URL
    transcription_model: str = TRANSCRIPTION_MODEL
    cleanup_url: str = BASE_URL
    cleanup_model: str = CLEANUP_MODEL
    hold: str = "Ctrl+Shift+Space"
    toggle: str = "Ctrl+Alt+Space"
    paste: str = "Ctrl+Alt+V"
    hold_cleanup: str = "Global"
    toggle_cleanup: str = "Global"
    exact: bool = False
    double_tap: bool = False
    original_field: bool = False
    context: bool = False
    edit_mode: bool = False
    vocabulary: str = ""
    language: str = ""
    prompt: str = ""
    microphone: str = "Default"
    remember_keys: bool = False

    def validate(self):
        self.transcription_url = validate_url(self.transcription_url)
        self.cleanup_url = validate_url(self.cleanup_url)
        for model in (self.transcription_model, self.cleanup_model):
            if not model.strip() or "\r" in model or "\n" in model:
                raise ValueError("Enter a valid model name for each provider.")

    @classmethod
    def load(cls):
        try:
            data = json.loads(FILE.read_text(encoding="utf-8"))
            defaults = cls()
            for field in fields(cls):
                value = data.get(field.name)
                if isinstance(value, type(getattr(defaults, field.name))):
                    setattr(defaults, field.name, value)
            return defaults
        except (OSError, ValueError, AttributeError):
            return cls()

    def save(self):
        DIRECTORY.mkdir(parents=True, exist_ok=True)
        temporary = FILE.with_suffix(".tmp")
        temporary.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        temporary.replace(FILE)


def credential_store():
    from keyring.backends.Windows import WinVaultKeyring
    return WinVaultKeyring()


def load_keys(settings):
    keys = [os.environ.get("GROQ_API_KEY", ""), ""]
    if settings.remember_keys:
        vault = credential_store()
        for index, name in enumerate(("transcription", "cleanup")):
            keys[index] = vault.get_password("Notype Windows", name) or keys[index]
    return keys


def save_keys(remember, keys):
    vault = credential_store()
    from keyring.errors import PasswordDeleteError
    for name, key in zip(("transcription", "cleanup"), keys):
        if remember and key:
            vault.set_password("Notype Windows", name, key)
        else:
            try:
                vault.delete_password("Notype Windows", name)
            except PasswordDeleteError:
                pass

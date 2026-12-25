"""API keys and shortcuts must survive a restart."""

import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import app
import settings
from settings import Settings


class Variable:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class Vault:
    def __init__(self):
        self.saved = {}

    def get_password(self, _service, name):
        return self.saved.get(name)

    def set_password(self, _service, name, key):
        self.saved[name] = key

    def delete_password(self, _service, name):
        from keyring.errors import PasswordDeleteError
        if self.saved.pop(name, None) is None:
            raise PasswordDeleteError()


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.vault = Vault()
        for patcher in (patch.object(settings, "DIRECTORY", Path(folder.name)),
                        patch.object(settings, "FILE", Path(folder.name) / "settings.json"),
                        patch.object(settings, "credential_store", return_value=self.vault),
                        patch.dict("os.environ", {"GROQ_API_KEY": ""})):
            patcher.start()
            self.addCleanup(patcher.stop)

    def window(self, saved=None, **options):
        saved = saved or Settings()
        return SimpleNamespace(
            settings=saved, shortcuts=app.get_shortcuts(saved), saved_keys=["", "", ""],
            keys=[Variable(" synthetic-key "), Variable(""), Variable(" backup-key ")], detail=Variable(""),
            options={name: Variable(value) for name, value in options.items()},
            refresh_shortcut_label=MagicMock())

    def test_key_survives_restart_without_save_button(self):
        app.Notype.save_key(self.window(remember_keys=True))
        self.assertEqual(settings.load_keys(Settings.load()), ["synthetic-key", "", "backup-key", "", ""])

    def test_ticking_remember_is_kept_with_the_key(self):
        off = Settings(remember_keys=False)
        off.save()
        app.Notype.save_key(self.window(off, remember_keys=True))
        self.assertEqual(settings.load_keys(Settings.load()), ["synthetic-key", "", "backup-key", "", ""])

    def test_key_is_not_stored_when_remember_is_off(self):
        app.Notype.save_key(self.window(Settings(remember_keys=False), remember_keys=False))
        self.assertEqual(self.vault.saved, {})

    def test_recorded_shortcut_survives_restart(self):
        window = self.window(hold="Ctrl+Alt+D")
        app.Notype.save_shortcut(window, "hold")
        self.assertEqual(Settings.load().hold, "Ctrl+Alt+D")
        self.assertEqual(window.shortcuts, app.get_shortcuts(Settings.load()))

    def test_conflicting_shortcut_is_rejected_and_restored(self):
        window = self.window(hold="Ctrl+Alt+V")
        with patch.object(app.messagebox, "showerror") as error:
            app.Notype.save_shortcut(window, "hold")
        error.assert_called_once()
        self.assertEqual(window.options["hold"].get(), "Ctrl+Shift+Space")
        self.assertFalse(settings.FILE.exists())

    def test_a_key_is_shared_only_with_the_same_address(self):
        window = SimpleNamespace(keys=[Variable("speech-key"), *[Variable("") for _ in range(4)]])
        same = Settings(backup_url=Settings().transcription_url)
        self.assertEqual(app.Notype.provider_keys(window, same), ("speech-key", "speech-key", "speech-key", ()))
        apart = Settings(backup_url="http://localhost:1/v1", cleanup_url="http://localhost:2/v1")
        self.assertEqual(app.Notype.provider_keys(window, apart), ("speech-key", "", "", ()))

    def test_exact_wording_settings_become_strength_none(self):
        for old, level in ({"exact": True}, "None"), ({"exact": False}, "Light"), ({"cleanup_level": "Loud"}, "Light"):
            settings.FILE.write_text(json.dumps({**old, "hold_cleanup": "Exact wording", "toggle_cleanup": "Cleanup"}), encoding="utf-8")
            loaded = Settings.load()
            self.assertEqual((loaded.cleanup_level, loaded.hold_cleanup, loaded.toggle_cleanup), (level, "None", "Light"))
            loaded.validate()
            self.assertEqual(loaded.exact, level == "None")

    def test_app_styles_survive_a_restart_and_bad_entries_are_dropped(self):
        Settings(styles={"work": "short and warm"}, place_levels={"email": "High"}, app_groups={"Notepad": "ai"}).save()
        loaded = Settings.load()
        self.assertEqual((loaded.styles, loaded.place_levels, loaded.app_groups),
                         ({"work": "short and warm"}, {"email": "High"}, {"Notepad": "ai"}))
        settings.FILE.write_text(json.dumps({"place_levels": {"email": ["x"], "attic": "High"}, "app_groups": {"a": [], " ": "ai"}, "about": "kept"}))
        loaded = Settings.load()
        self.assertEqual((loaded.place_levels, loaded.app_groups, loaded.about), ({}, {}, "kept"))

    def test_a_rewrite_shortcut_never_costs_the_users_own_shortcuts(self):
        saved = Settings(hold="F9", rewrites=[dict(name="Tighten", instruction="Shorter", shortcut="F9")])
        window = SimpleNamespace(settings=saved, options={})
        shortcuts = app.Notype.without_clashes(window)
        self.assertEqual(sorted(shortcuts), ["ask", "hold", "paste", "toggle", "undo"])
        self.assertEqual((saved.hold, saved.rewrites[0]["shortcut"]), ("F9", ""))

    def test_the_old_language_code_becomes_the_list(self):
        settings.FILE.write_text('{"transcription_language": "hi"}')
        loaded = Settings.load()
        self.assertEqual(loaded.languages, "hi")
        loaded.languages = "en, hi"
        loaded.validate()
        self.assertEqual(loaded.transcription_language, "")  # An older build then lets the service detect the language.

    def test_settings_saved_before_the_backup_existed_still_load(self):
        settings.FILE.write_text('{"transcription_url": "http://localhost:5/v1", "max_audio_mb": 12, "microphone": "3: Desk Mic"}')
        loaded = Settings.load()
        loaded.validate()
        self.assertEqual((loaded.transcription_url, loaded.max_audio_mb, loaded.microphone, loaded.backup_url, loaded.max_minutes),
                         ("http://localhost:5/v1", 12, "3: Desk Mic", "", 20))


if __name__ == "__main__":
    unittest.main()

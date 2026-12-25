"""Synthetic speech: what the profile counts, stores and forgets."""

from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import app
from settings import Settings
from voice_profile import VoiceProfile, telling


class VoiceProfileTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "voice.dat"

    def test_learning_is_opt_in(self):
        self.assertFalse(Settings().voice_profile)
        self.assertFalse(Settings().learn_corrections)

    def test_counts_telling_words_only(self):
        self.assertEqual(telling("The garden, and the Garden! It’s 42 naïve."), {"garden": 2, "naïve": 1})

    def test_totals_survive_a_restart_without_readable_text(self):
        profile = VoiceProfile(self.path)
        profile.heard("Water the garden near Wrenlow garden", 3)
        profile.heard("", 5)
        profile.learned([("Renlo", "Wrenlow"), ("zin", "Removed")])
        self.assertNotIn(b"garden", self.path.read_bytes())
        facts = VoiceProfile(self.path).summary("Wrenlow")
        self.assertEqual((facts["spoken"], facts["dictations"], facts["pace"]), (6, 1, 120))
        self.assertEqual(facts["words"], [("garden", 2), ("near", 1), ("water", 1), ("Wrenlow", 1)])
        self.assertEqual([entry[:2] for entry in facts["learned"]], [["Renlo", "Wrenlow"]])
        profile.clear()
        self.assertFalse(self.path.exists())
        self.assertEqual(profile.summary()["spoken"], 0)

    def test_an_unreadable_file_starts_afresh(self):
        self.path.write_bytes(b"synthetic damage")
        profile = VoiceProfile(self.path)
        profile.heard("garden", 1)
        self.assertEqual(VoiceProfile(self.path).summary()["spoken"], 1)

    def learn(self, settings, found, taught=()):
        window = Mock(settings=settings, corrected=app.Counter(), taught=set(taught))
        with patch.object(Settings, "save"):
            app.Notype.learn(window, found, (1, 2))
        return window

    def test_a_learned_word_is_announced_once(self):
        window = self.learn(Settings(voice_profile=False), [("Renlo", "Wrenlow", True)])
        self.assertEqual(window.overlay.notice.call_args.args[:3], ("New word added to vocabulary", "Wrenlow", (1, 2)))
        window.profile.learned.assert_not_called()  # The profile is off.
        self.learn(Settings(vocabulary="Wrenlow"), [("Renlo", "Wrenlow", True)]).overlay.notice.assert_not_called()
        self.learn(Settings(voice_profile=True), [("Renlo", "Wrenlow", True)]).profile.learned.assert_called_once_with(
            [("Renlo", "Wrenlow")])

    def test_finishing_a_fix_replaces_the_half_typed_word(self):
        half = Settings(vocabulary="Kept\nWren")
        window = self.learn(half, [("Wren", "Wrenlow", True)], taught=["Wren"])
        self.assertEqual(window.settings.vocabulary, "Kept\nWrenlow")
        window = self.learn(half, [("Wren", "Wrenlow", True)])  # The user wrote this one, so it stays.
        self.assertEqual(window.settings.vocabulary, "Kept\nWren\nWrenlow")

    def test_turning_it_off_asks_before_deleting(self):
        for answer in (True, False):
            window = SimpleNamespace(settings=Settings(voice_profile=True), profile=Mock(), refresh_profile=Mock(),
                                     options={"voice_profile": Mock(get=lambda: False)})
            window.clear_profile = lambda question: app.Notype.clear_profile(window, question)
            with patch.object(Settings, "save"), patch.object(app.messagebox, "askyesno", return_value=answer):
                app.Notype.save_switch(window, "voice_profile")
            self.assertFalse(window.settings.voice_profile)
            self.assertEqual(window.profile.clear.called, answer)


if __name__ == "__main__":
    unittest.main()

from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import media


class Fake(SimpleNamespace):
    def __init__(self, name, program, volume, playing=True, own=False):
        super().__init__(name=name, program=program, volume=volume, playing=playing, own=own)

    def get(self):
        return self.volume

    def set(self, volume):
        self.volume = volume


class MediaTests(unittest.TestCase):
    def test_only_playing_media_goes_to_five_percent_and_comes_back(self):
        music, paused, call, talk, notype, faint = found = [
            Fake("a", "player.exe", .8), Fake("b", "film.exe", .7, playing=False), Fake("c", "zoom.exe", .9),
            Fake("d", "browser.exe", .6), Fake("e", "notype.exe", 1.0, own=True), Fake("f", "soft.exe", .03)]
        before = {}
        media.lower(found, before, ["browser.exe"])
        self.assertEqual([session.volume for session in found], [.05, .7, .9, .6, 1.0, .03])
        paused.playing = True  # Starts while the user speaks.
        media.lower(found, before, ["browser.exe"])
        self.assertEqual((music.volume, paused.volume, before), (.05, .05, {"a": .8, "b": .7}))
        media.restore(found, before)
        self.assertEqual([session.volume for session in found], [.8, .7, .9, .6, 1.0, .03])
        self.assertEqual(before, {})

    def test_a_volume_the_user_changes_meanwhile_stays(self):
        music, before = Fake("a", "player.exe", .8), {}
        media.lower([music], before)
        music.volume = .4
        media.lower([music], before)
        media.restore([music], before)
        self.assertEqual((music.volume, before), (.4, {}))

    def test_a_closed_program_gets_its_volume_back_when_it_returns(self):
        with tempfile.TemporaryDirectory() as folder, patch("calls.microphone_users", return_value=[]):
            file, music = Path(folder) / "lowered.json", Fake("a", "player.exe", .8)
            with patch.object(media, "sessions", side_effect=lambda: [music] if music.volume > .05 else []):
                volume = media.MediaVolume(file)
                volume.begin()
                for _ in range(200):
                    if music.volume == .05:
                        break
                    volume.stop.wait(.01)
                volume.close()
            self.assertEqual((music.volume, file.exists()), (.05, True))
            with patch.object(media, "sessions", return_value=[music]):
                media.MediaVolume(file).close()  # The next launch
            self.assertEqual((music.volume, file.exists()), (.8, False))


if __name__ == "__main__":
    unittest.main()

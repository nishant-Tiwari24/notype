"""Notype's sounds start at once and never fail loudly. Nothing here is heard: the speakers are replaced."""

import threading
import unittest
from unittest.mock import MagicMock, patch

from endpoints import Speaker

CLICK = b"\x01\x02" * 320


class SpeakerTests(unittest.TestCase):
    def setUp(self):
        self.done, self.slowly = threading.Event(), []
        self.speaker = Speaker(lambda pcm: (self.slowly.append(pcm), self.done.set()))

    def play(self, start, *sounds):
        """Run the speaker's own thread with start in place of Windows."""
        with patch.object(Speaker, "start", start):
            for sound in sounds:
                self.speaker.play(sound)
            self.assertTrue(self.done.wait(5))

    def test_it_stops_when_the_sound_is_over(self):
        client, heard = MagicMock(), []
        client.Stop.side_effect = self.done.set
        def start(speaker, pcm):
            speaker.client = client
            heard.append(pcm)
        self.play(start, b"", CLICK)
        self.assertEqual((heard, self.slowly), ([b"", CLICK], []))
        client.Stop.assert_called_once()  # Not after getting ready, only after the click.

    def test_unplugged_speakers_are_opened_again(self):
        tries = []
        def start(speaker, pcm):
            tries.append(speaker.client)
            if len(tries) == 1:
                raise OSError("synthetic: unplugged")
            self.done.set()
            speaker.client = MagicMock()
        self.speaker.client = "old"
        self.play(start, CLICK)
        self.assertEqual((tries, self.slowly), (["old", None], []))

    def test_without_speakers_the_slow_way_is_tried_and_getting_ready_is_silent(self):
        self.play(MagicMock(side_effect=OSError("synthetic: none")), b"", CLICK)
        self.assertEqual(self.slowly, [CLICK])


if __name__ == "__main__":
    unittest.main()

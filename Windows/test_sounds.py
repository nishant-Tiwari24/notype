"""Notype's own sounds: short, never clipped, and silent when the volume is 0."""

from array import array
import unittest

import sounds


class SoundTests(unittest.TestCase):
    def test_sounds_are_short_and_never_too_loud(self):
        for name, longest in (("down", .03), ("up", .03), ("landed", .1), ("question", .7)):
            loud, soft = (array("h", sounds.pcm(name, volume, 0)) for volume in (100, 10))
            self.assertLess(len(loud) / sounds.RATE, longest)
            self.assertLess(max(map(abs, loud)), 20_000)
            self.assertGreater(max(map(abs, loud)), 5 * max(map(abs, soft)))
            self.assertLess(abs(loud[-1]), 300)  # It fades out instead of clicking.
            self.assertFalse(any(array("h", sounds.pcm(name, 0))))


if __name__ == "__main__":
    unittest.main()

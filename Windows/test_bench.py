"""The comparison must score known answers correctly before anyone trusts it."""

import tempfile
from pathlib import Path
import unittest

import bench


class ScoreTests(unittest.TestCase):
    def test_known_answers(self):
        for expected, heard, answer in (
            ("one two three four", "One, two; THREE four!", (0, 4)),
            ("one two three four", "one two tree four", (1, 4)),
            ("one two three four", "one three four", (1, 4)),
            ("one two three four", "one two and three four", (1, 4)),
            ("one two three four", "", (4, 4)),
            ("one two", "a b c d", (4, 2)),
            ("room 212 | room two twelve", "Room two twelve.", (0, 3)),
            ("let's go", "lets go", (0, 2)),
            ("a tent, a bag", "1. A tent\n2. A bag", (0, 4)),
            ("कल मीटिंग है", "कल मीटिंग है।", (0, 3)),
        ):
            self.assertEqual(bench.errors(expected, heard), answer, heard)

    def test_the_phrases_cover_what_was_promised(self):
        self.assertEqual(len(bench.PHRASES), 20)
        kinds = {kind for kind, _, _ in bench.PHRASES}
        self.assertEqual(kinds, {"short chat", "quiet, almost whispered", "email", "list", "change of mind", "names and numbers", "code terms",
                                 "Hindi and English", "30 seconds"})
        self.assertIn(len(bench.PHRASES[-1][1].split()), range(70, 95))
        self.assertEqual(bench.rate(bench.score({number: expected.split(" | ")[-1] for number, (_, _, expected) in enumerate(bench.PHRASES, 1)})), 0)

    def test_both_apps_side_by_side(self):
        with tempfile.TemporaryDirectory() as folder:
            files = [str(Path(folder) / name) for name in ("notype.txt", "flow.txt")]
            for name in files:
                bench.main(["template", name])
            with self.assertRaises(FileExistsError):
                bench.main(["template", files[0]])
            filled = "".join(f"## {number}\n{expected.split(' | ')[0]}\n" for number, (_, _, expected) in enumerate(bench.PHRASES, 1))
            Path(files[0]).write_text(filled, encoding="utf-8")
            table = bench.compare(files)
        self.assertRegex(table.splitlines()[0], r"notype\s+flow")
        self.assertRegex(table.splitlines()[-1], r" 0\.0%\s+100\.0%")
        self.assertEqual(table.count("missing"), 20)

    def test_times(self):
        self.assertIn("Median 0.90 s, slowest 2.00 s", bench.times("0.8\n0.9\n2.0\n"))


if __name__ == "__main__":
    unittest.main()

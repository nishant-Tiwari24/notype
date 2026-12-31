"""Synthetic corrections: what is learned, what is ignored, and when watching stops."""

import unittest
from unittest.mock import patch

import dictionary
from dictionary import CorrectionWatcher, apply, corrections, learn, spelling_hint


class DictionaryTests(unittest.TestCase):
    def test_learns_respelled_names(self):
        self.assertEqual(corrections("Please ask Renlo about it.", "Please ask Wrenlow about it."), [("Renlo", "Wrenlow", True)])
        self.assertEqual(corrections("I use zin tricks daily now.", "I use Zyntrix daily now."), [("zin tricks", "Zyntrix", True)])
        self.assertEqual(corrections("Push it to github today.", "Push it to GitHub today."), [("github", "GitHub", True)])

    def test_ordinary_words_are_not_names(self):
        self.assertEqual(corrections("Check the recieve queue again.", "Check the receive queue again."),
                         [("recieve", "receive", False)])

    def test_a_name_that_starts_a_sentence_is_learned_at_once(self):
        self.assertEqual(corrections("Wrenlo is my city.", "Wrenlow is my city."), [("Wrenlo", "Wrenlow", True)])

    def test_replaces_a_heard_spelling_whatever_its_capitals(self):
        vocabulary = "cube control => kubectl"
        for text in ("run cube control now", "run Cube control now", "run Cube Control now", "run CUBE CONTROL now"):
            self.assertEqual(apply(text, vocabulary), "run kubectl now", text)
        self.assertEqual(apply("Cube controls stay.", vocabulary), "Cube controls stay.")

    def test_ignores_changes_of_mind(self):
        for before, after in (("See you on Monday then.", "See you on Sunday then."),
                              ("Send the blue one.", "Send the large one."),
                              ("Send the file.", "Send the file. Thanks!"),
                              ("send it now please", "Send it now, please."),
                              ("One short line here.", "Something entirely different was typed.")):
            self.assertEqual(corrections(before, after), [], before)

    def test_learned_terms_are_hints_and_written_rules_replace(self):
        vocabulary = learn("renlo => Wrenlow", ["Zyntrix", "Wrenlow", "Zyntrix"])
        self.assertEqual(vocabulary, "renlo => Wrenlow\nZyntrix")
        self.assertEqual(apply("renlo and renlos met", vocabulary), "Wrenlow and renlos met")
        self.assertEqual(apply("on github", "GitHub"), "on GitHub")
        self.assertEqual(apply("will you", "Will"), "will you")
        self.assertEqual(spelling_hint(vocabulary), "Wrenlow, Zyntrix")
        self.assertLessEqual(len(spelling_hint("\n".join(f"Synthetic{n}" for n in range(200)))), 600)

    def watch(self, fields):
        found = []
        reads = iter(fields)
        with patch("dictionary.threading.Thread"):
            watcher = CorrectionWatcher(lambda: next(reads, None), "Ask Renlo today.", found.extend)
        with patch.object(watcher.stopped, "wait", return_value=False):
            watcher.run()
        return found

    def test_watcher(self):
        start, fixed = "Before. Ask Renlo today. After", "Before. Ask Wrenlow today. After"
        self.assertEqual(self.watch([start, start, fixed, fixed]), [("Renlo", "Wrenlow", True)])
        self.assertEqual(self.watch([start] + [fixed] * 9), [("Renlo", "Wrenlow", True)])
        self.assertEqual(self.watch([start, "Other text", fixed]), [])
        self.assertEqual(self.watch(["Unrelated"] * 9), [])
        self.assertEqual(self.watch([None]), [])


if __name__ == "__main__":
    unittest.main()

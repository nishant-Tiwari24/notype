"""Word and snippet lists: importing, and showing changes. Invented data only."""

import unittest

from dictionary import entries, rows_to_text
from lists import EntryList, changes, decode, parse_import


class ImportTests(unittest.TestCase):
    def test_csv_and_text(self):
        self.assertEqual(parse_import("Heard,Correct\nrenlo,Wrenlow\n,Zyntrix\nJuniper\n", False),
                         ([("renlo", "Wrenlow"), ("", "Zyntrix"), ("", "Juniper")], 0))
        self.assertEqual(parse_import('sign off;"Best;\nWren"\nalone\n', True), ([("sign off", "Best;\nWren")], 1))
        self.assertEqual(parse_import("renlo => Wrenlow\nZyntrix\n\n", False), ([("renlo", "Wrenlow"), ("", "Zyntrix")], 0))
        self.assertEqual(parse_import("", False), ([], 0))

    def test_encodings(self):
        for encoding in ("utf-8", "utf-8-sig", "utf-16", "cp1252"):
            self.assertEqual(decode("Café".encode(encoding)), "Café")

    def test_entries_the_user_has_win_over_imported_ones(self):
        window = EntryList.__new__(EntryList)
        window.rows = [("renlo", "Wrenlow"), ("", "Zyntrix")]
        self.assertEqual(window.fresh([("Renlo", "Other"), ("", "zyntrix"), ("", "Juniper"), ("", "Juniper")]), [("", "Juniper")])

    def test_words_are_stored_as_older_versions_expect(self):
        rows = [("renlo", "Wrenlow"), ("", "Zyntrix")]
        self.assertEqual(rows_to_text(rows), "renlo => Wrenlow\nZyntrix")
        self.assertEqual(list(entries(rows_to_text(rows))), rows)
        with self.assertRaises(ValueError):
            rows_to_text([("a", "")])


class ChangesTests(unittest.TestCase):
    def test_words_are_marked_as_removed_or_added(self):
        pieces = list(changes("send the big file", "send the file now"))
        self.assertEqual("".join(text for kind, text in pieces if kind != "added"), "send the big file")
        self.assertEqual("".join(text for kind, text in pieces if kind != "removed"), "send the file now")
        self.assertIn(("added", " now"), pieces)


if __name__ == "__main__":
    unittest.main()

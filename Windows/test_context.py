import unittest
from unittest.mock import patch

from context import Snapshot, insertion_target


class ContextTests(unittest.TestCase):
    @patch("context.focused_target", return_value=(1, 2))
    @patch("context.capture", return_value=Snapshot((1, 2), (1,), "changed"))
    def test_selection_change_blocks_edit(self, _capture, _focus):
        self.assertIsNone(insertion_target(Snapshot((1, 2), (1,), "original"), True, False))

    @patch("context.focused_target", return_value=(3, 4))
    @patch("context.capture", return_value=Snapshot((3, 4), (3,)))
    def test_focused_and_original_field_modes(self, _capture, _focus):
        original = Snapshot((1, 2), (1,))
        self.assertEqual(insertion_target(original, False, False), (3, 4))
        self.assertIsNone(insertion_target(original, False, True))

    @patch("context.focused_target", return_value=(1, 2))
    @patch("context.capture", return_value=Snapshot((1, 2), (1,), password=True))
    def test_protected_field_blocks_paste(self, _capture, _focus):
        self.assertIsNone(insertion_target(Snapshot(), False, False))

import unittest
from unittest.mock import patch

from windows_input import NativeField, Shortcut, get_shortcuts, replace_native, type_text, unicode_inputs
from settings import Settings


class InputTests(unittest.TestCase):
    def test_unicode_surrogate_pairs(self):
        events = unicode_inputs("A😀")
        self.assertEqual([event.data.keyboard.scan for event in events],
                         [65, 65, 0xD83D, 0xD83D, 0xDE00, 0xDE00])
        self.assertEqual([event.data.keyboard.flags for event in events], [4, 6] * 3)

    def test_shortcut_validation(self):
        self.assertEqual(Shortcut.parse("Ctrl+Alt+Space"), Shortcut(3, 0x20))
        self.assertEqual(Shortcut.parse("Shift+Ctrl+F9"), Shortcut(6, 0x78))
        with self.assertRaises(ValueError):
            Shortcut.parse("Space")
        with self.assertRaises(ValueError):
            get_shortcuts(Settings(hold="Ctrl+Alt+V"))

    @patch("windows_input.modifiers_released", return_value=True)
    @patch("windows_input.focused_target", return_value=(3, 4))
    @patch("windows_input.user32.SendInput")
    def test_changed_focus_prevents_input(self, send, _focus, _modifiers):
        self.assertFalse(type_text("synthetic", (1, 2)))
        send.assert_not_called()

    @patch("windows_input.modifiers_released", return_value=True)
    @patch("windows_input.focused_target", return_value=(1, 2))
    @patch("windows_input.user32.SendInput", return_value=1)
    def test_incomplete_input_returns_failure(self, _send, _focus, _modifiers):
        self.assertFalse(type_text("x", (1, 2)))

    @patch("windows_input.send_message")
    @patch("windows_input.native_field")
    def test_background_edit_checks_original_state(self, field, send):
        original = NativeField(10, 20, (2, 2), "before")
        field.return_value = (NativeField(10, 20, (1, 1), "before"), "AB")
        self.assertFalse(replace_native((1, 10), original, " C"))
        send.assert_not_called()

    @patch("windows_input.send_message")
    @patch("windows_input.native_field")
    def test_background_edit_verifies_result(self, field, send):
        original = NativeField(10, 20, (1, 3), "before")
        field.side_effect = [(original, "ABCD"), (NativeField(10, 20, (2, 2), "after"), "AXD")]
        self.assertTrue(replace_native((1, 10), original, "X"))
        send.assert_called_once()


if __name__ == "__main__":
    unittest.main()

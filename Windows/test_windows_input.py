import ctypes as ct
import queue
import unittest
from unittest.mock import patch

import windows_input
from windows_input import (KeyboardHook, NativeField, Shortcut, get_shortcuts, native_char_bounds,
                           normalize_native_newlines, replace_native, type_text, unicode_inputs)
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

    def test_side_specific_modifier_shortcuts(self):
        right = Shortcut.parse("Right Ctrl")
        self.assertTrue(right.matches({0xA3}))
        self.assertFalse(right.matches({0xA2}))
        self.assertFalse(right.matches({0xA3, 0x41}))
        left = Shortcut.parse("Left Ctrl")
        self.assertTrue(left.matches({0xA2}))
        get_shortcuts(Settings(hold="Right Ctrl", toggle="Left Ctrl"))
        self.assertEqual(Shortcut.parse("F9"), Shortcut(0, 0x78))

    def test_mouse_button_shortcuts(self):
        self.assertEqual(Shortcut.parse("Mouse 4"), Shortcut(0, 0x05))
        self.assertEqual(Shortcut.parse("Ctrl+Middle Mouse"), Shortcut(2, 0x04))
        self.assertTrue(Shortcut.parse("Mouse 5").hook_required)
        for unsafe in ("Left Mouse", "Right Mouse", "Mouse 1"):
            with self.assertRaises(ValueError):
                Shortcut.parse(unsafe)

    @patch("windows_input.focused_target", return_value=(1, 2))
    @patch("windows_input.user32")
    def test_mouse_button_is_held_and_withheld_from_other_apps(self, user32, _focus):
        user32.GetAsyncKeyState.return_value = 0
        user32.CallNextHookEx.return_value = 0
        shortcuts, messages = {"hold": Shortcut.parse("Mouse 4")}, queue.Queue()
        hook = KeyboardHook(shortcuts, messages, shortcuts)

        def send(message, button=1):
            event = windows_input.LowLevelMouse(data=button << 16)
            return hook.handle_mouse(0, message, ct.addressof(event))
        self.assertEqual(send(0x0200), 0)  # Movement passes.
        self.assertEqual(send(0x020B, 2), 0)  # So do buttons that are not shortcuts.
        self.assertEqual(send(0x020B), 1)
        self.assertEqual(messages.get_nowait(), ("hold", (1, 2)))
        self.assertTrue(shortcuts["hold"].pressed())
        self.assertEqual(send(0x020C), 1)
        self.assertFalse(shortcuts["hold"].pressed())
        self.assertTrue(messages.empty())
        hook.close()

    @patch("windows_input.modifiers_released", return_value=True)
    @patch("windows_input.focused_target", return_value=(3, 4))
    @patch("windows_input.user32.SendInput")
    def test_changed_focus_prevents_input(self, send, _focus, _modifiers):
        self.assertFalse(type_text("synthetic", (1, 2)))
        send.assert_not_called()

    def test_each_kind_of_window_gets_its_own_paste_keys(self):
        for program, expected in (("notepad", [0x11, 0x56, 0x56, 0x11]), ("WindowsTerminal", [0x10, 0x2D, 0x2D, 0x10]),
                                  ("mintty", [0x10, 0x2D, 0x2D, 0x10])):
            with self.subTest(program=program), patch("windows_input.focused_target", return_value=(1, 2)), \
                    patch("windows_input.modifiers_released", return_value=True), \
                    patch("windows_input.window_metadata", return_value=(program, "")), \
                    patch("windows_input.user32.SendInput", return_value=4) as send:
                self.assertTrue(windows_input.paste_keys((1, 2)))
                keys = [event.data.keyboard for event in send.call_args.args[1]]
                self.assertEqual([key.vk for key in keys], expected)
                self.assertEqual([key.flags & 2 for key in keys], [0, 0, 2, 2])

    def test_a_console_window_is_a_terminal_whatever_runs_in_it(self):
        def kind(_handle, buffer, _length):
            buffer.value = "ConsoleWindowClass"
            return 1
        with patch("windows_input.user32.GetClassNameW", side_effect=kind):
            self.assertEqual(windows_input.window_metadata((0, 0))[0], "conhost")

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

    def test_native_char_bounds_and_newline_normalization(self):
        # Classic Edit counts CRLF as 2 UTF-16 units and surrogate pairs as 2.
        self.assertEqual(native_char_bounds("a\r\n😀b", (3, 5), richedit=False), (3, 4))
        self.assertEqual(native_char_bounds("a\r\n😀b", (5, 6), richedit=False), (4, 5))
        # RichEdit counts CRLF as 1 unit and surrogate pairs as 2.
        self.assertEqual(native_char_bounds("a\r\n😀\r\nb", (5, 6), richedit=True), (6, 7))
        # Select All in RichEdit can report ctrl_len + 1 for its trailing EOP.
        self.assertEqual(native_char_bounds("a\r\n😀\r\nb", (0, 7), richedit=True), (0, 7))
        # Mid-surrogate or out-of-range offsets are rejected safely.
        self.assertIsNone(native_char_bounds("a😀b", (2, 3), richedit=True))
        self.assertIsNone(native_char_bounds("ab", (3, 3), richedit=False))
        self.assertEqual(normalize_native_newlines("a\nb\rc\r\nd", richedit=True), "a\r\nb\r\nc\r\nd")
        self.assertEqual(normalize_native_newlines("a\nb\rc\r\nd", richedit=False), "a\nb\rc\r\nd")

    @patch("windows_input.send_message")
    @patch("windows_input.native_field")
    def test_background_edit_richedit_verifies_crlf_normalization(self, field, send):
        original = NativeField(10, 20, (5, 6), "before", richedit=True)
        field.side_effect = [
            (original, "a\r\n😀\r\nb"),
            (NativeField(10, 20, (16, 16), "after", richedit=True), "a\r\n😀\r\nline1\r\nline2"),
        ]
        self.assertTrue(replace_native((1, 10), original, "line1\nline2"))
        send.assert_called_once()


if __name__ == "__main__":
    unittest.main()

import queue
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from audio import Capture, Microphone
from overlay import RecordingOverlay
from windows_input import Hotkey, Shortcut, user32


class DesktopCoreTests(unittest.TestCase):
    def test_idle_microphone_discards_frames_and_caps_capture(self):
        microphone = Microphone()
        packet = b"\x01\x00" * 8
        status = SimpleNamespace(input_overflow=False)
        microphone.receive(packet, 8, None, status)
        self.assertIsNone(microphone.capture)
        capture = Capture(microphone, 16000, 10)
        microphone.capture = capture
        microphone.receive(packet, 8, None, status)
        self.assertEqual(capture.bytes_recorded, 10)
        self.assertTrue(capture.limited)
        microphone.receive(packet, 8, None, status)
        self.assertEqual(b"".join(capture.chunks), packet[:10])

    def test_native_overlay_does_not_activate_or_accept_mouse_input(self):
        overlay = RecordingOverlay(None)
        try:
            if not overlay.handle:
                self.skipTest("No native window station is available")
            attributes = user32.GetWindowLongW(overlay.handle, -20)
            self.assertEqual(attributes & (0x08000000 | 0x00080000 | 0x00000020), 0x08000000 | 0x00080000 | 0x00000020)
            self.assertFalse(user32.IsWindowVisible(overlay.handle))
            self.assertEqual(overlay.window_proc(overlay.handle, 0x0021, 0, 0), 3)
        finally:
            overlay.close()

    @patch("windows_input.focused_target", return_value=(10, 11))
    def test_global_hotkey_message_delivery(self, _focus):
        messages = queue.Queue()
        hotkey = Hotkey(messages, {"hold": Shortcut.parse("Ctrl+Shift+F21")})
        try:
            self.assertTrue(hotkey.ready.wait(timeout=3))
            if not messages.empty():
                self.skipTest("The test shortcut could not be registered")
            self.assertTrue(user32.PostThreadMessageW(hotkey.thread_id, 0x0312, 1, 0))
            self.assertEqual(messages.get(timeout=3), ("hold", (10, 11)))
        finally:
            hotkey.close()
        self.assertFalse(hotkey.thread.is_alive())


if __name__ == "__main__":
    unittest.main()

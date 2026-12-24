import unittest
from unittest.mock import Mock, patch

import clipboard
from clipboard import Clipboard


class ClipboardTests(unittest.TestCase):
    """The user's own clipboard must survive a paste. Windows is replaced, so the real clipboard is never touched."""

    def setUp(self):
        self.number, self.written = 98, {}
        windows = Mock()
        windows.GetClipboardSequenceNumber.side_effect = lambda: self.number
        windows.EmptyClipboard.side_effect = lambda: self.written.clear() or True
        windows.RegisterClipboardFormatW.side_effect = {"CanIncludeInClipboardHistory": 501, "CanUploadToCloudClipboard": 502}.get
        for change in (patch.object(clipboard, "user32", windows),
                       patch.object(clipboard, "write_data", side_effect=self.written.__setitem__),
                       patch.object(clipboard, "saved", return_value={13: b"mine", 49: b"<b>mine</b>"})):
            change.start()
            self.addCleanup(change.stop)
        self.clipboard = Clipboard(Mock())

    def test_everything_the_user_copied_comes_back(self):
        self.clipboard.remember()
        self.assertTrue(self.clipboard.stage("dictated"))
        clipboard.saved.assert_called_once()  # Copied ahead of time, not while the user waits.
        self.assertEqual(self.written[13], "dictated".encode("utf-16-le") + b"\0\0")
        self.clipboard.restore()
        self.assertEqual({key: self.written[key] for key in (13, 49)}, {13: b"mine", 49: b"<b>mine</b>"})

    def test_a_copy_made_since_is_read_again(self):
        self.clipboard.remember()
        self.number += 1
        self.assertTrue(self.clipboard.stage("dictated"))
        self.assertEqual(clipboard.saved.call_count, 2)

    def test_a_clipboard_that_cannot_be_kept_is_left_alone(self):
        clipboard.saved.return_value = None
        self.assertFalse(self.clipboard.stage("dictated"))
        self.assertEqual(self.written, {})

    def test_does_not_restore_over_new_copy(self):
        self.clipboard.stage("dictated")
        self.number += 1
        self.written.clear()
        self.clipboard.restore()
        self.assertEqual((self.written, self.clipboard.pending), ({}, None))


if __name__ == "__main__":
    unittest.main()

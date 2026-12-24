"""Windows clipboard paste that puts the user's own clipboard back afterwards."""

import ctypes as ct
from ctypes import wintypes as wt
import time

from windows_input import focused_target, modifiers_released, paste_keys, user32, kernel32

user32.GetClipboardSequenceNumber.restype = wt.DWORD
user32.OpenClipboard.argtypes = [wt.HWND]
user32.OpenClipboard.restype = wt.BOOL
user32.EmptyClipboard.restype = wt.BOOL
user32.CloseClipboard.restype = wt.BOOL
user32.CountClipboardFormats.restype = ct.c_int
user32.EnumClipboardFormats.argtypes = [wt.UINT]
user32.EnumClipboardFormats.restype = wt.UINT
user32.GetClipboardFormatNameW.argtypes = [wt.UINT, wt.LPWSTR, ct.c_int]
user32.GetClipboardData.argtypes = [wt.UINT]
user32.GetClipboardData.restype = wt.HANDLE
user32.RegisterClipboardFormatW.argtypes = [wt.LPCWSTR]
user32.RegisterClipboardFormatW.restype = wt.UINT
user32.SetClipboardData.argtypes = [wt.UINT, wt.HANDLE]
user32.SetClipboardData.restype = wt.HANDLE
kernel32.GlobalAlloc.argtypes = [wt.UINT, ct.c_size_t]
kernel32.GlobalAlloc.restype = wt.HANDLE
kernel32.GlobalLock.argtypes = [wt.HANDLE]
kernel32.GlobalLock.restype = ct.c_void_p
kernel32.GlobalSize.argtypes = [wt.HANDLE]
kernel32.GlobalSize.restype = ct.c_size_t
kernel32.GlobalUnlock.argtypes = [wt.HANDLE]
kernel32.GlobalFree.argtypes = [wt.HANDLE]
kernel32.GlobalFree.restype = wt.HANDLE

HANDLES = (2, 3, 9, 14)  # Bitmap, metafile, palette and enhanced metafile
LIVE = ("DataObject", "Ole Private Data")  # Pointers into the program that copied, useless once it no longer owns the clipboard
SAVE_BYTES, SAVE_SECONDS = 64_000_000, .4
RESTORE_MS = 500  # A busy app needs a moment to read what was pasted.


def sequence():
    return user32.GetClipboardSequenceNumber()


def write_data(format_id, data):
    handle = kernel32.GlobalAlloc(0x0002, len(data))
    if not handle:
        raise OSError("Could not allocate clipboard data.")
    pointer = kernel32.GlobalLock(handle)
    if not pointer:
        kernel32.GlobalFree(handle)
        raise OSError("Could not access clipboard data.")
    try:
        ct.memmove(pointer, data, len(data))
    finally:
        kernel32.GlobalUnlock(handle)
    if not user32.SetClipboardData(format_id, handle):
        kernel32.GlobalFree(handle)
        raise OSError("Could not set clipboard data.")


def saved():
    """Copy everything on the clipboard, as {format: bytes}. None when it is busy, too large, too slow or cannot be copied."""
    if not user32.OpenClipboard(None):
        return None
    try:
        data, total, deadline, format_id = {}, 0, time.monotonic() + SAVE_SECONDS, 0
        count = user32.CountClipboardFormats()
        while format_id := user32.EnumClipboardFormats(format_id):
            if format_id in HANDLES or 0x80 <= format_id <= 0x8E or 0x300 <= format_id <= 0x3FF:
                continue  # Drawing handles, not memory. Windows makes bitmaps from the picture data that is copied.
            name = ct.create_unicode_buffer(64)
            if user32.GetClipboardFormatNameW(format_id, name, len(name)) and name.value in LIVE:
                continue
            handle = user32.GetClipboardData(format_id)
            size = kernel32.GlobalSize(handle) if handle else 0
            total += size
            if total > SAVE_BYTES or time.monotonic() > deadline:
                return None
            pointer = kernel32.GlobalLock(handle) if size else None
            if pointer:
                try:
                    data[format_id] = ct.string_at(pointer, size)
                finally:
                    kernel32.GlobalUnlock(handle)
        return data if data or not count else None
    finally:
        user32.CloseClipboard()


class Clipboard:
    def __init__(self, root, error_callback=None):
        self.root = root
        self.owner = root.winfo_id()
        self.pending = None
        self.remembered = None, None
        self.timer = None
        self.error_callback = error_callback

    def remember(self):
        """Copy the user's clipboard while the text is still being written, so pasting does not have to wait for it."""
        if self.pending is None:
            number = sequence()
            self.remembered = number, saved()

    def restore(self):
        if self.timer is not None:
            self.root.after_cancel(self.timer)
            self.timer = None
        if self.pending is None:
            return
        original, temporary_sequence = self.pending
        self.pending = None
        if sequence() != temporary_sequence:
            return  # A new user copy takes precedence.
        try:
            if not user32.OpenClipboard(self.owner):
                raise OSError("The clipboard is busy.")
            try:
                if sequence() == temporary_sequence:
                    user32.EmptyClipboard()
                    for format_id, data in original.items():
                        write_data(format_id, data)
                    if original:
                        self.label(False, original)  # Clipboard history already has it.
            finally:
                user32.CloseClipboard()
        except OSError:
            if self.error_callback:
                self.error_callback("The clipboard could not be restored automatically.")

    @staticmethod
    def label(history, present=()):
        """Say whether clipboard history may keep this. It is never sent to other devices."""
        for name, value in (("CanIncludeInClipboardHistory", int(history)), ("CanUploadToCloudClipboard", 0)):
            format_id = user32.RegisterClipboardFormatW(name)
            if format_id and format_id not in present:
                write_data(format_id, value.to_bytes(4, "little"))

    def stage(self, text, preserve=True, history=False):
        if "\x00" in text:
            return False
        self.restore()
        old_sequence = sequence()
        original = None
        if preserve:
            number, original = self.remembered
            if number != old_sequence:
                original = saved()
            if original is None:
                return False
        self.remembered = None, None
        if not user32.OpenClipboard(self.owner):
            return False
        changed = False
        successful = False
        try:
            if sequence() != old_sequence or not user32.EmptyClipboard():
                return False
            changed = True
            write_data(13, text.encode("utf-16-le") + b"\x00\x00")
            self.label(history)
            successful = True
        except (OSError, UnicodeError):
            successful = False
        finally:
            user32.CloseClipboard()
            if changed and preserve:
                self.pending = (original, sequence())
        if not successful:
            self.restore()
            return False
        return True

    def paste(self, text, target, preserve=True, history=False):
        if not target or focused_target() != target or not modifiers_released():
            return False
        if not self.stage(text, preserve, history) or not paste_keys(target):
            self.restore()
            return False
        if preserve:
            self.timer = self.root.after(RESTORE_MS, self.restore)
        return True

    def record(self, text, preserve=True):
        if not self.stage(text, preserve, True):
            return False
        if preserve:
            self.timer = self.root.after(RESTORE_MS, self.restore)
        return True

    def close(self):
        self.restore()

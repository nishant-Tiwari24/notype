"""Native Windows hotkey and Unicode input without modifying the clipboard."""

import ctypes as ct
from ctypes import wintypes as wt
import hashlib
import os
import threading
from dataclasses import dataclass

user32 = ct.WinDLL("user32", use_last_error=True)
kernel32 = ct.WinDLL("kernel32", use_last_error=True)


class KeyboardInput(ct.Structure):
    _fields_ = [("vk", wt.WORD), ("scan", wt.WORD), ("flags", wt.DWORD),
                ("time", wt.DWORD), ("extra", ct.c_size_t)]


class MouseInput(ct.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("data", wt.DWORD),
                ("flags", wt.DWORD), ("time", wt.DWORD), ("extra", ct.c_size_t)]


class HardwareInput(ct.Structure):
    _fields_ = [("message", wt.DWORD), ("low", wt.WORD), ("high", wt.WORD)]


class InputData(ct.Union):
    _fields_ = [("keyboard", KeyboardInput), ("mouse", MouseInput), ("hardware", HardwareInput)]


class Input(ct.Structure):
    _fields_ = [("type", wt.DWORD), ("data", InputData)]


class GuiThreadInfo(ct.Structure):
    _fields_ = [("size", wt.DWORD), ("flags", wt.DWORD), ("active", wt.HWND),
                ("focus", wt.HWND), ("capture", wt.HWND), ("menu_owner", wt.HWND),
                ("move_size", wt.HWND), ("caret", wt.HWND), ("caret_rect", wt.RECT)]


user32.GetForegroundWindow.restype = wt.HWND
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ct.POINTER(wt.DWORD)]
user32.GetWindowThreadProcessId.restype = wt.DWORD
user32.GetGUIThreadInfo.argtypes = [wt.DWORD, ct.POINTER(GuiThreadInfo)]
user32.GetGUIThreadInfo.restype = wt.BOOL
user32.SendInput.argtypes = [wt.UINT, ct.POINTER(Input), ct.c_int]
user32.SendInput.restype = wt.UINT
user32.GetAsyncKeyState.argtypes = [ct.c_int]
user32.GetAsyncKeyState.restype = ct.c_short
user32.RegisterHotKey.argtypes = [wt.HWND, ct.c_int, wt.UINT, wt.UINT]
user32.RegisterHotKey.restype = wt.BOOL
user32.UnregisterHotKey.argtypes = [wt.HWND, ct.c_int]
user32.GetMessageW.argtypes = [ct.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
user32.GetMessageW.restype = ct.c_int
user32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]
kernel32.GetCurrentThreadId.restype = wt.DWORD
kernel32.CreateEventW.argtypes = [ct.c_void_p, wt.BOOL, wt.BOOL, wt.LPCWSTR]
kernel32.CreateEventW.restype = wt.HANDLE
kernel32.SetEvent.argtypes = [wt.HANDLE]
kernel32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
kernel32.WaitForSingleObject.restype = wt.DWORD
kernel32.CloseHandle.argtypes = [wt.HANDLE]
user32.IsWindow.argtypes = [wt.HWND]
user32.IsWindow.restype = wt.BOOL
user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ct.c_int]
user32.GetClassNameW.restype = ct.c_int
user32.GetWindowLongW.argtypes = [wt.HWND, ct.c_int]
user32.GetWindowLongW.restype = wt.LONG
user32.SendMessageTimeoutW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM,
                                      wt.UINT, wt.UINT, ct.POINTER(ct.c_size_t)]
user32.SendMessageTimeoutW.restype = wt.LPARAM


def focused_target():
    window = user32.GetForegroundWindow()
    process = wt.DWORD()
    if not window or not user32.GetWindowThreadProcessId(window, ct.byref(process)):
        return None
    if process.value == os.getpid():
        return None
    info = GuiThreadInfo(size=ct.sizeof(GuiThreadInfo))
    if window and user32.GetGUIThreadInfo(0, ct.byref(info)) and info.focus:
        return window, info.focus
    return None


def modifiers_released():
    return not any(user32.GetAsyncKeyState(key) & 0x8000 for key in (0x10, 0x11, 0x12, 0x5B, 0x5C, 0x20))


MODIFIERS = {"alt": (1, (0x12,)), "ctrl": (2, (0x11,)),
             "shift": (4, (0x10,)), "win": (8, (0x5B, 0x5C))}
KEYS = {"space": 0x20, "enter": 0x0D, "tab": 0x09,
        **{f"f{i}": 0x6F + i for i in range(1, 25)},
        **{chr(i).lower(): i for i in range(0x30, 0x3A)},
        **{chr(i).lower(): i for i in range(0x41, 0x5B)}}


@dataclass(frozen=True)
class Shortcut:
    modifiers: int
    key: int

    @classmethod
    def parse(cls, text):
        parts = [part.strip().lower() for part in text.split("+")]
        if (len(parts) < 2 or parts[-1] not in KEYS or len(set(parts)) != len(parts)
                or any(part not in MODIFIERS for part in parts[:-1])):
            raise ValueError("Use a shortcut such as Ctrl+Alt+Space, Ctrl+Shift+F9, or Win+V.")
        return cls(sum(MODIFIERS[part][0] for part in parts[:-1]), KEYS[parts[-1]])

    def pressed(self):
        return bool(user32.GetAsyncKeyState(self.key) & 0x8000) and all(
            any(user32.GetAsyncKeyState(key) & 0x8000 for key in keys)
            for mask, keys in MODIFIERS.values() if self.modifiers & mask
        )


def get_shortcuts(settings):
    shortcuts = {name: Shortcut.parse(getattr(settings, name)) for name in ("hold", "toggle", "paste")}
    if len(set(shortcuts.values())) != len(shortcuts):
        raise ValueError("Hold, toggle, and Paste Again must use different shortcuts.")
    return shortcuts


def unicode_inputs(text):
    encoded = text.encode("utf-16-le")
    events = []
    for offset in range(0, len(encoded), 2):
        unit = int.from_bytes(encoded[offset:offset + 2], "little")
        for flags in (0x0004, 0x0004 | 0x0002):  # KEYEVENTF_UNICODE, KEYEVENTF_KEYUP
            events.append(Input(1, InputData(keyboard=KeyboardInput(0, unit, flags, 0, 0))))
    return events


def type_text(text, target):
    if not target or focused_target() != target or not modifiers_released():
        return False
    # A multiline packet could submit commands in a terminal. Users can copy
    # such results explicitly, or use verified native edit-control insertion.
    if any(character in text for character in ("\r", "\n", "\x00")):
        return False
    events = unicode_inputs(text)
    if not events:
        return True
    array = (Input * len(events))(*events)
    return user32.SendInput(len(array), array, ct.sizeof(Input)) == len(array)


@dataclass(frozen=True)
class NativeField:
    handle: int
    process: int
    selection: tuple
    digest: str


def send_message(handle, message, wparam=0, lparam=0):
    result = ct.c_size_t()
    if not user32.SendMessageTimeoutW(handle, message, wparam, lparam, 0x0002, 350, ct.byref(result)):
        raise OSError("The edit control did not respond.")
    return result.value


def native_field(target):
    """Capture an editable Win32 control's selection and content fingerprint."""
    if not target:
        return None
    _, handle = target
    name = ct.create_unicode_buffer(128)
    process = wt.DWORD()
    if (not user32.IsWindow(handle) or not user32.GetClassNameW(handle, name, len(name))
            or not user32.GetWindowThreadProcessId(handle, ct.byref(process))):
        return None
    if name.value.lower() not in ("edit", "richedit20w", "richedit50w", "richeditd2dpt"):
        return None
    if user32.GetWindowLongW(handle, -16) & (0x0020 | 0x0800):  # ES_PASSWORD, ES_READONLY
        return None
    try:
        length = send_message(handle, 0x000E)  # WM_GETTEXTLENGTH
        if length > 32_000:
            return None
        contents = ct.create_unicode_buffer(length + 1)
        send_message(handle, 0x000D, len(contents), ct.addressof(contents))  # WM_GETTEXT
        start, end = wt.DWORD(), wt.DWORD()
        send_message(handle, 0x00B0, ct.addressof(start), ct.addressof(end))  # EM_GETSEL
        text = contents.value
        digest = hashlib.sha256(text.encode("utf-16-le")).hexdigest()
        return NativeField(handle, process.value, (start.value, end.value), digest), text
    except (OSError, UnicodeError):
        return None


def replace_native(target, original, text):
    """Write to an unchanged native edit control and verify the full result."""
    if not original or "\x00" in text:
        return False
    current = native_field(target)
    if not current or current[0] != original:
        return False
    content = current[1].encode("utf-16-le")
    start, end = original.selection
    expected = content[:start * 2] + text.encode("utf-16-le") + content[end * 2:]
    buffer = ct.create_unicode_buffer(text)
    try:
        send_message(original.handle, 0x00C2, 1, ct.addressof(buffer))  # EM_REPLACESEL, undoable
    except OSError:
        return False
    after = native_field(target)
    return bool(after and after[1].encode("utf-16-le") == expected)


class Hotkey:
    def __init__(self, messages, shortcuts):
        self.messages = messages
        self.shortcuts = shortcuts
        self.thread_id = None
        self.ready = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        self.thread_id = kernel32.GetCurrentThreadId()
        message = wt.MSG()
        registered = {}
        for identifier, (name, shortcut) in enumerate(self.shortcuts.items(), 1):
            if user32.RegisterHotKey(None, identifier, shortcut.modifiers | 0x4000, shortcut.key):
                registered[identifier] = name
            else:
                self.messages.put(("hotkey_error", name))
        self.ready.set()
        if not registered:
            return
        try:
            while user32.GetMessageW(ct.byref(message), None, 0, 0) > 0:
                if message.message == 0x0312 and message.wParam in registered:
                    self.messages.put((registered[message.wParam], focused_target()))
        finally:
            for identifier in registered:
                user32.UnregisterHotKey(None, identifier)

    def close(self):
        if self.ready.wait(timeout=1) and self.thread.is_alive():
            user32.PostThreadMessageW(self.thread_id, 0x0012, 0, 0)  # WM_QUIT
            self.thread.join(timeout=1)


class SingleInstance:
    """Second launches ask the original tray process to show its window."""

    def __init__(self):
        self.event = kernel32.CreateEventW(None, False, False, "Local\\NotypeWindowsShow")
        if not self.event:
            raise ct.WinError(ct.get_last_error())
        self.already_running = ct.get_last_error() == 183  # ERROR_ALREADY_EXISTS
        if self.already_running:
            kernel32.SetEvent(self.event)

    def show_requested(self):
        return kernel32.WaitForSingleObject(self.event, 0) == 0

    def close(self):
        kernel32.CloseHandle(self.event)

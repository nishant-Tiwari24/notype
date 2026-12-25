"""Native Windows hotkey and Unicode input without modifying the clipboard."""

import ctypes as ct
from ctypes import wintypes as wt
import hashlib
import os
from pathlib import PureWindowsPath
import re
import sys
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
user32.PeekMessageW.argtypes = [ct.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT]
user32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]
kernel32.GetCurrentThreadId.restype = wt.DWORD
kernel32.CreateEventW.argtypes = [ct.c_void_p, wt.BOOL, wt.BOOL, wt.LPCWSTR]
kernel32.CreateEventW.restype = wt.HANDLE
kernel32.SetEvent.argtypes = [wt.HANDLE]
kernel32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
kernel32.WaitForSingleObject.restype = wt.DWORD
kernel32.CloseHandle.argtypes = [wt.HANDLE]
kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ct.POINTER(wt.DWORD)]
kernel32.QueryFullProcessImageNameW.restype = wt.BOOL
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.IsWindowVisible.restype = wt.BOOL
user32.IsIconic.argtypes = [wt.HWND]
user32.IsIconic.restype = wt.BOOL
user32.ShowWindow.argtypes = [wt.HWND, ct.c_int]
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.SetForegroundWindow.restype = wt.BOOL
user32.GetWindow.argtypes = [wt.HWND, wt.UINT]
user32.GetWindow.restype = wt.HWND
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ct.c_int]
user32.GetWindowTextW.restype = ct.c_int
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


RICHEDIT_CLASSES = ("richedit20w", "richedit50w", "richeditd2dpt")
NATIVE_EDIT_CLASSES = ("edit", *RICHEDIT_CLASSES)


def native_password(target):
    if not target:
        return False
    handle = target[1]
    name = ct.create_unicode_buffer(128)
    return bool(user32.GetClassNameW(handle, name, len(name)) and name.value.lower() in NATIVE_EDIT_CLASSES
                and user32.GetWindowLongW(handle, -16) & 0x0020)


def modifiers_released():
    return not any(user32.GetAsyncKeyState(key) & 0x8000 for key in (0x10, 0x11, 0x12, 0x5B, 0x5C, 0x20))


MODIFIERS = {"alt": (1, (0x12,)), "ctrl": (2, (0x11,)),
             "shift": (4, (0x10,)), "win": (8, (0x5B, 0x5C))}
SIDES = {"leftalt": (1, 0xA4), "rightalt": (1, 0xA5), "leftctrl": (2, 0xA2), "rightctrl": (2, 0xA3),
         "leftshift": (4, 0xA0), "rightshift": (4, 0xA1), "leftwin": (8, 0x5B), "rightwin": (8, 0x5C)}
SIDE_MASKS = {key: mask for mask, key in SIDES.values()}
MOUSE = {"middlemouse": 0x04, "mouse4": 0x05, "mouse5": 0x06}  # Left and right clicks stay with Windows.
HELD = set()  # Shortcut keys and buttons withheld from other apps, which Windows itself no longer reports as down.
KEYS = {**MOUSE, "space": 0x20, "enter": 0x0D, "tab": 0x09,
        **{f"f{i}": 0x6F + i for i in range(1, 25)},
        **{chr(i).lower(): i for i in range(0x30, 0x3A)},
        **{chr(i).lower(): i for i in range(0x41, 0x5B)}}


@dataclass(frozen=True)
class Shortcut:
    modifiers: int
    key: int
    sides: tuple = ()

    @property
    def hook_required(self):
        return bool(self.sides) or self.key == 0 or self.key in MOUSE.values()

    @classmethod
    def parse(cls, text):
        if not text.strip() or text.strip().casefold() == "disabled":
            return None
        parts = [part.strip().lower().replace(" ", "") for part in text.split("+")]
        key = KEYS.get(parts[-1], 0)
        modifier_parts = parts[:-1] if key else parts
        if (len(set(parts)) != len(parts) or any(part not in MODIFIERS and part not in SIDES for part in modifier_parts)
                or (not modifier_parts and not 0x70 <= key <= 0x87 and key not in MOUSE.values())):
            raise ValueError("Use Ctrl+Alt+Space, F9, Mouse 4, or a modifier such as Right Ctrl.")
        modifiers = 0
        sides = []
        for part in modifier_parts:
            if part in MODIFIERS:
                mask = MODIFIERS[part][0]
                if modifiers & mask:
                    raise ValueError("Avoid redundant shortcut modifiers.")
            else:
                mask, side = SIDES[part]
                if any(MODIFIERS.get(other, (0,))[0] == mask for other in modifier_parts):
                    raise ValueError("Choose a generic modifier or specific sides, not both.")
                sides.append(side)
            modifiers |= mask
        if not key and not modifiers:
            raise ValueError("Choose a valid shortcut.")
        return cls(modifiers, key, tuple(sorted(sides)))

    def pressed(self):
        return (not self.key or self.key in HELD or bool(user32.GetAsyncKeyState(self.key) & 0x8000)) and all(
            any(user32.GetAsyncKeyState(key) & 0x8000 for key in keys)
            for mask, keys in MODIFIERS.values() if self.modifiers & mask
        ) and all(user32.GetAsyncKeyState(key) & 0x8000 for key in self.sides)

    def matches(self, pressed):
        mask = 0
        for key in pressed:
            mask |= SIDE_MASKS.get(key, 0)
        if mask != self.modifiers or (self.key and self.key not in pressed):
            return False
        if self.key and any(key not in SIDE_MASKS and key != self.key for key in pressed):
            return False
        if not self.key and any(key not in SIDE_MASKS for key in pressed):
            return False
        for side in self.sides:
            if side not in pressed:
                return False
            group = SIDE_MASKS[side]
            if any(key in pressed and key not in self.sides for key, other_group in SIDE_MASKS.items()
                   if other_group == group):
                return False
        return True


def get_shortcuts(settings):
    shortcuts = {name: shortcut for name in ("hold", "toggle", "paste", "ask", "undo")
                 if (shortcut := Shortcut.parse(getattr(settings, name))) is not None}
    for index, item in enumerate(settings.rewrites):
        if item["shortcut"].strip() and (shortcut := Shortcut.parse(item["shortcut"])) is not None:
            shortcuts[f"rewrite_{index}"] = shortcut
    if settings.edit_mode and settings.edit_style == "Manual":
        extra = MODIFIERS.get(settings.edit_modifier.lower())
        if not extra:
            raise ValueError("Choose a valid extra Edit Mode modifier.")
        for name in ("hold", "toggle"):
            shortcut = shortcuts.get(name)
            if shortcut is None:
                continue
            if shortcut.modifiers & extra[0]:
                raise ValueError("The Edit Mode modifier is already part of a dictation shortcut.")
            shortcuts[f"edit_{name}"] = Shortcut(shortcut.modifiers | extra[0], shortcut.key, shortcut.sides)
    values = list(shortcuts.values())
    for index, shortcut in enumerate(values):
        for other in values[index + 1:]:
            if (shortcut.modifiers, shortcut.key) != (other.modifiers, other.key):
                continue
            disjoint = False
            for group in (1, 2, 4, 8):
                left = {key for key in shortcut.sides if SIDE_MASKS[key] == group}
                right = {key for key in other.sides if SIDE_MASKS[key] == group}
                if left and right and left != right:
                    disjoint = True
            if not disjoint:
                raise ValueError("Every shortcut must be different, including Ask Notype and Edit Mode.")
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


def press_enter(target):
    if not target or focused_target() != target or not modifiers_released():
        return False
    events = [Input(1, InputData(keyboard=KeyboardInput(0x0D, 0, flags, 0, 0))) for flags in (0, 2)]
    array = (Input * 2)(*events)
    return user32.SendInput(2, array, ct.sizeof(Input)) == 2


# These paste with Shift+Insert, while Ctrl+V may be a control character. Other terminals were not tried, so text is typed there.
PASTING_TERMINALS = ("windowsterminal", "cmd", "powershell", "pwsh", "conhost", "mintty")
TERMINAL_PASTE = 5000  # Windows Terminal asks before it pastes more than this.


def paste_keys(target):
    if not target or focused_target() != target or not modifiers_released():
        return False
    keys = ((0x11, 0), (0x56, 0), (0x56, 2), (0x11, 2))
    if window_metadata(target)[0].lower() in PASTING_TERMINALS:
        keys = ((0x10, 0), (0x2D, 1), (0x2D, 3), (0x10, 2))  # Without the extended flag, Insert is a number-pad key.
    events = [Input(1, InputData(keyboard=KeyboardInput(key, 0, flags, 0, 0))) for key, flags in keys]
    array = (Input * len(events))(*events)
    return user32.SendInput(len(array), array, ct.sizeof(Input)) == len(array)


def running_apps():
    from routing import RunningApp
    apps = []
    callback_type = ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

    @callback_type
    def visit(handle, _data):
        if not user32.IsWindowVisible(handle) or user32.GetWindow(handle, 4):  # GW_OWNER
            return True
        process = wt.DWORD()
        user32.GetWindowThreadProcessId(handle, ct.byref(process))
        if process.value in (0, os.getpid()):
            return True
        access = kernel32.OpenProcess(0x1000, False, process.value)
        if access:
            try:
                name = ct.create_unicode_buffer(1024)
                length = wt.DWORD(len(name))
                if kernel32.QueryFullProcessImageNameW(access, 0, name, ct.byref(length)):
                    apps.append(RunningApp(PureWindowsPath(name.value).stem, handle))
            finally:
                kernel32.CloseHandle(access)
        return True

    user32.EnumWindows.argtypes = [callback_type, wt.LPARAM]
    user32.EnumWindows(visit, 0)
    return apps


class ProcessEntry(ct.Structure):
    _fields_ = [("size", wt.DWORD), ("usage", wt.DWORD), ("process", wt.DWORD), ("heap", ct.c_void_p), ("module", wt.DWORD),
                ("threads", wt.DWORD), ("parent", wt.DWORD), ("priority", wt.LONG), ("flags", wt.DWORD), ("name", wt.WCHAR * 260)]


def program_of(process):
    """The file name of a process in small letters. For a web view, that of the app it belongs to, such as Teams."""
    snapshot = ct.WinDLL("kernel32").CreateToolhelp32Snapshot
    snapshot.restype = wt.HANDLE
    handle, entry, known = wt.HANDLE(snapshot(2, 0)), ProcessEntry(size=ct.sizeof(ProcessEntry)), {}
    try:
        more = kernel32.Process32FirstW(handle, ct.byref(entry))
        while more:
            known[entry.process] = entry.parent, entry.name.lower()
            more = kernel32.Process32NextW(handle, ct.byref(entry))
    finally:
        kernel32.CloseHandle(handle)
    parent, name = known.get(process, (0, ""))
    for _ in range(5):
        if name != "msedgewebview2.exe":
            break
        parent, name = known.get(parent, (0, ""))
    return name


def window_metadata(target):
    if not target:
        return "", ""
    handle = target[0]
    title = ct.create_unicode_buffer(256)
    user32.GetWindowTextW(handle, title, len(title))
    process = wt.DWORD()
    user32.GetWindowThreadProcessId(handle, ct.byref(process))
    access = kernel32.OpenProcess(0x1000, False, process.value)
    name = ""
    if access:
        try:
            path = ct.create_unicode_buffer(1024)
            length = wt.DWORD(len(path))
            if kernel32.QueryFullProcessImageNameW(access, 0, path, ct.byref(length)):
                name = PureWindowsPath(path.value).stem
        finally:
            kernel32.CloseHandle(access)
    kind = ct.create_unicode_buffer(32)
    if (name.lower() not in PASTING_TERMINALS and user32.GetClassNameW(handle, kind, len(kind))
            and kind.value == "ConsoleWindowClass"):
        name = "conhost"  # A console window goes by the name of the program running in it.
    return name, title.value[:200]


def activate_app(app):
    # Revalidate the process and window together before focusing the destination.
    if app not in running_apps():
        return None
    if user32.IsIconic(app.handle):
        user32.ShowWindow(app.handle, 9)  # SW_RESTORE
    user32.SetForegroundWindow(app.handle)
    if user32.GetForegroundWindow() != app.handle:
        return None
    return focused_target()


def activate_window(handle):
    if not handle or not user32.IsWindow(handle):
        return False
    if user32.IsIconic(handle):
        user32.ShowWindow(handle, 9)
    user32.SetForegroundWindow(handle)
    return user32.GetForegroundWindow() == handle


def restore_window(previous, temporary_target):
    if previous and temporary_target and focused_target() == temporary_target:
        activate_window(previous)


@dataclass(frozen=True)
class NativeField:
    handle: int
    process: int
    selection: tuple
    digest: str
    richedit: bool = False


def native_char_bounds(text, selection, richedit=False):
    """Map EM_GETSEL offsets to Python string indices (start, end), or None if invalid."""
    start, end = selection
    if start < 0 or end < start:
        return None
    mapping = {}
    index = 0
    control_pos = 0
    length = len(text)
    while index < length:
        mapping[control_pos] = index
        if richedit and text[index] == "\r" and index + 1 < length and text[index + 1] == "\n":
            index += 2
            control_pos += 1
        else:
            unit_width = 2 if ord(text[index]) > 0xFFFF else 1
            index += 1
            control_pos += unit_width
    mapping[control_pos] = length
    if richedit:
        # RichEdit Select All (EM_SETSEL 0, -1) includes an implicit trailing EOP unit.
        mapping[control_pos + 1] = length
    if start not in mapping or end not in mapping:
        return None
    return mapping[start], mapping[end]


def normalize_native_newlines(text, richedit=False):
    """Match RichEdit's CRLF normalization when verifying EM_REPLACESEL."""
    if richedit:
        return re.sub(r"\r\n|\r|\n", "\r\n", text)
    return text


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
    class_name = name.value.lower()
    if class_name not in NATIVE_EDIT_CLASSES:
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
        return NativeField(handle, process.value, (start.value, end.value), digest, class_name in RICHEDIT_CLASSES), text
    except (OSError, UnicodeError):
        return None


def replace_native(target, original, text):
    """Write to an unchanged native edit control and verify the full result."""
    if not original or "\x00" in text:
        return False
    current = native_field(target)
    if not current or current[0] != original:
        return False
    bounds = native_char_bounds(current[1], original.selection, original.richedit)
    if bounds is None:
        return False
    start, end = bounds
    inserted = normalize_native_newlines(text, original.richedit)
    expected = (current[1][:start] + inserted + current[1][end:]).encode("utf-16-le")
    buffer = ct.create_unicode_buffer(text)
    try:
        send_message(original.handle, 0x00C2, 1, ct.addressof(buffer))  # EM_REPLACESEL, undoable
    except OSError:
        return False
    after = native_field(target)
    return bool(after and after[1].encode("utf-16-le") == expected)


def select_native(target, shown):
    """Select the text Notype inserted in a native control, if it is still there exactly. Returns the field, or None."""
    current = native_field(target)
    if not current or not shown:
        return None
    field, text = current
    wanted = normalize_native_newlines(shown, field.richedit)
    bounds = native_char_bounds(text, field.selection, field.richedit)
    if bounds and text[:bounds[1]].endswith(wanted):
        start = bounds[1] - len(wanted)  # Right before the caret, where inserting left it.
    elif text.count(wanted) == 1:
        start = text.index(wanted)
    else:
        return None
    if continues(shown, text[start + len(wanted):]):
        return None

    def offset(index):
        lines = text.count("\r\n", 0, index) if field.richedit else 0
        return len(text[:index].encode("utf-16-le")) // 2 - lines
    span = offset(start), offset(start + len(wanted))
    try:
        send_message(field.handle, 0x00B1, *span)  # EM_SETSEL
    except OSError:
        return None
    selected = native_field(target)
    return selected[0] if selected and selected[1] == text and selected[0].selection == span else None


def continues(text, following):
    """True when the user has typed on to the last word, as in "ok" and "okay"."""
    return text[-1:].isalnum() and following[:1].isalnum()


class Hotkey:
    def __init__(self, messages, shortcuts):
        self.messages = messages
        self.shortcuts = shortcuts
        self.thread_id = None
        self.escaping = False
        self.ready = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        self.thread_id = kernel32.GetCurrentThreadId()
        message = wt.MSG()
        user32.PeekMessageW(ct.byref(message), None, 0, 0, 0)  # Creates the queue, so no request to this thread is missed.
        registered = {}
        hook_shortcuts = {}
        for identifier, (name, shortcut) in enumerate(self.shortcuts.items(), 1):
            if shortcut.hook_required:
                hook_shortcuts[name] = shortcut
                continue
            if user32.RegisterHotKey(None, identifier, shortcut.modifiers | 0x4000, shortcut.key):
                registered[identifier] = name
            else:
                self.messages.put(("hotkey_error", name))
        hook = KeyboardHook(hook_shortcuts, self.messages, self.shortcuts) if hook_shortcuts else None
        escape = None
        self.ready.set()
        try:
            while user32.GetMessageW(ct.byref(message), None, 0, 0) > 0:
                if message.message == 0x0312 and message.wParam == ESCAPE_ID:
                    self.messages.put(("cancel", None))
                elif message.message == 0x0312 and message.wParam in registered:
                    self.messages.put((registered[message.wParam], focused_target()))
                elif message.message == ESCAPE_REQUEST:
                    if escape:
                        escape.close()
                    escape = EscapeKey(self.messages) if message.wParam else None
        finally:
            if escape:
                escape.close()
            if hook:
                hook.close()
            for identifier in registered:
                user32.UnregisterHotKey(None, identifier)

    def escape(self, wanted):
        """Take Esc from other apps while a dictation is active, and give it back as soon as it is not."""
        if wanted != self.escaping and self.ready.is_set():
            self.escaping = bool(user32.PostThreadMessageW(self.thread_id, ESCAPE_REQUEST, int(wanted), 0)) and wanted

    def close(self):
        if self.ready.wait(timeout=1) and self.thread.is_alive():
            user32.PostThreadMessageW(self.thread_id, 0x0012, 0, 0)  # WM_QUIT
            self.thread.join(timeout=1)


class LowLevelKeyboard(ct.Structure):
    _fields_ = [("vk", wt.DWORD), ("scan", wt.DWORD), ("flags", wt.DWORD),
                ("time", wt.DWORD), ("extra", ct.c_size_t)]


ESCAPE_ID, ESCAPE_REQUEST = 0x4E54, 0x8001  # WM_APP + 1


class LowLevelMouse(ct.Structure):
    _fields_ = [("point", wt.POINT), ("data", wt.DWORD), ("flags", wt.DWORD), ("time", wt.DWORD), ("extra", ct.c_size_t)]


HOOK_CALLBACK = ct.WINFUNCTYPE(ct.c_ssize_t, ct.c_int, wt.WPARAM, wt.LPARAM)
user32.SetWindowsHookExW.argtypes = [ct.c_int, HOOK_CALLBACK, wt.HMODULE, wt.DWORD]
user32.SetWindowsHookExW.restype = wt.HANDLE
user32.CallNextHookEx.argtypes = [wt.HANDLE, ct.c_int, wt.WPARAM, wt.LPARAM]
user32.CallNextHookEx.restype = ct.c_ssize_t
user32.UnhookWindowsHookEx.argtypes = [wt.HANDLE]
kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
kernel32.GetModuleHandleW.restype = wt.HMODULE


class EscapeKey:
    """Esc, held only while a dictation is active. Create and close it on the hotkey thread."""

    def __init__(self, messages):
        self.messages, self.down = messages, False
        user32.RegisterHotKey(None, ESCAPE_ID, 0x4000, 0x1B)
        # Windows reserves Ctrl+Esc and Ctrl+Shift+Esc, so Esc with a held shortcut needs a hook.
        self.callback = HOOK_CALLBACK(self.handle_event)
        self.handle = user32.SetWindowsHookExW(13, self.callback, kernel32.GetModuleHandleW(None), 0)

    def handle_event(self, code, message, data):
        if code >= 0 and ct.cast(data, ct.POINTER(LowLevelKeyboard)).contents.vk == 0x1B:
            down = message in (0x0100, 0x0104)
            if down and not self.down:
                self.messages.put(("cancel", None))
            if down or self.down:
                self.down = down
                return 1
        return user32.CallNextHookEx(self.handle, code, message, data)

    def close(self):
        user32.UnregisterHotKey(None, ESCAPE_ID)
        if self.handle:
            user32.UnhookWindowsHookEx(self.handle)
            self.handle = None


class KeyboardHook:
    """Optional low-level hooks for side-specific, modifier-only and mouse-button shortcuts."""

    def __init__(self, shortcuts, messages, all_shortcuts):
        self.shortcuts = shortcuts
        self.all_shortcuts = all_shortcuts
        self.messages = messages
        self.pressed = {key for key in SIDE_MASKS if user32.GetAsyncKeyState(key) & 0x8000}
        self.active = set()
        self.pending_taps = {}
        self.suppressed = set()
        self.callback = HOOK_CALLBACK(self.handle_event)
        self.handle = None
        self.handle = user32.SetWindowsHookExW(13, self.callback, kernel32.GetModuleHandleW(None), 0)
        self.mouse_handle = None
        self.buttons = {shortcut.key for shortcut in shortcuts.values()} & set(MOUSE.values())
        if self.buttons:  # Installed only when needed: Windows reports every mouse movement to it.
            # Answer within about a millisecond even while the interface is busy, or the pointer would stutter.
            ct.WinDLL("winmm").timeBeginPeriod(1)
            self.switch_interval = sys.getswitchinterval()
            sys.setswitchinterval(.0002)
            self.mouse_callback = HOOK_CALLBACK(self.handle_mouse)
            self.mouse_handle = user32.SetWindowsHookExW(14, self.mouse_callback, kernel32.GetModuleHandleW(None), 0)
        for name, shortcut in shortcuts.items():
            if not self.handle or shortcut.key in self.buttons and not self.mouse_handle:
                messages.put(("hotkey_error", name))

    def handle_event(self, code, message, data):
        if code < 0:
            return user32.CallNextHookEx(self.handle, code, message, data)
        event = ct.cast(data, ct.POINTER(LowLevelKeyboard)).contents
        if event.flags & 0x10:  # Ignore input injected by Notype or other automation.
            return user32.CallNextHookEx(self.handle, code, message, data)
        key = event.vk
        if key == 0x10:
            key = 0xA1 if event.scan == 0x36 else 0xA0
        elif key == 0x11:
            key = 0xA3 if event.flags & 1 else 0xA2
        elif key == 0x12:
            key = 0xA5 if event.flags & 1 else 0xA4
        if message in (0x0100, 0x0104, 0x0101, 0x0105) and self.change(key, message in (0x0100, 0x0104)):
            return 1
        return user32.CallNextHookEx(self.handle, code, message, data)

    def handle_mouse(self, code, message, data):
        if code >= 0 and message in (0x0207, 0x0208, 0x020B, 0x020C):  # Middle and side buttons, down and up
            event = ct.cast(data, ct.POINTER(LowLevelMouse)).contents
            key = 0x04 if message < 0x020B else 0x04 + (event.data >> 16)
            if key in self.buttons and not event.flags & 1 and self.change(key, message in (0x0207, 0x020B)):
                return 1
        return user32.CallNextHookEx(self.mouse_handle, code, message, data)

    def change(self, key, down):
        """Track a key or button. Returns whether to withhold it from other apps."""
        if down:
            before = set(self.active)
            self.pressed.add(key)
            matches = {name for name, shortcut in self.shortcuts.items() if shortcut.matches(self.pressed)}
            activated = matches - before
            for name in activated:
                if self.shortcuts[name].key == 0 and name not in ("hold", "edit_hold"):
                    self.pending_taps[name] = focused_target()
                else:
                    self.messages.put((name, focused_target()))
                if self.shortcuts[name].key == key and key not in SIDE_MASKS:
                    self.suppressed.add(key)
                    HELD.add(key)
            self.pending_taps = {name: target for name, target in self.pending_taps.items() if name in matches}
            toggle_matched = any("toggle" in name and shortcut.matches(self.pressed)
                                 for name, shortcut in self.all_shortcuts.items())
            if key not in SIDE_MASKS and not toggle_matched:
                if any(name in before and self.shortcuts[name].key == 0 for name in ("hold", "edit_hold")
                       if name in self.shortcuts):
                    self.messages.put(("shortcut_interference", None))
            self.active = matches
        else:
            self.pressed.discard(key)
            for name, target in list(self.pending_taps.items()):
                if not self.shortcuts[name].matches(self.pressed):
                    self.messages.put((name, target))
                    self.pending_taps.pop(name)
            self.active = {name for name in self.active if self.shortcuts[name].matches(self.pressed)}
            HELD.discard(key)
            if key in self.suppressed:
                self.suppressed.remove(key)
                return True
        return key in self.suppressed

    def close(self):
        HELD.clear()
        if self.buttons:
            ct.WinDLL("winmm").timeEndPeriod(1)
            sys.setswitchinterval(self.switch_interval)
            self.buttons = set()
        if self.mouse_handle:
            user32.UnhookWindowsHookEx(self.mouse_handle)
        if self.handle:
            user32.UnhookWindowsHookEx(self.handle)


class LastInput(ct.Structure):
    _fields_ = [("size", wt.UINT), ("time", wt.DWORD)]


def idle_seconds():
    """How long nobody has touched the keyboard or mouse."""
    last = LastInput(size=ct.sizeof(LastInput))
    if not user32.GetLastInputInfo(ct.byref(last)):
        return 0
    return ((kernel32.GetTickCount() - last.time) & 0xffffffff) / 1000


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

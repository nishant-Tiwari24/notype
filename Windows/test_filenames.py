"""Spoken file names in editors. Invented names only."""

import subprocess
import sys
import unittest
from unittest.mock import MagicMock, patch

import context
from context import ContextTask, Snapshot
from filenames import apply, found_in
from pipeline import process_text
from settings import Settings

NAMES = ["app.py", "test_recovery.py", "README.md", "userProfile.tsx", "zyntrix-core.py"]


LIST_WINDOW = """
import ctypes as ct
from ctypes import wintypes as wt
u = ct.WinDLL("user32")
u.CreateWindowExW.restype = wt.HWND
u.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD] + [ct.c_int] * 4 + [wt.HWND, wt.HMENU, wt.HINSTANCE, ct.c_void_p]
u.SendMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPCWSTR]
window = u.CreateWindowExW(0x08000080, "Static", "main.py - synthetic", 0x90000000, -3000, 0, 300, 200, None, None, None, None)
box = u.CreateWindowExW(0, "ListBox", "", 0x50000000, 0, 0, 300, 200, window, None, None, None)
for name in ("app.py", "zyntrix-core.py"):
    u.SendMessageW(box, 0x0180, 0, name)
print(window, flush=True)
message = wt.MSG()
while u.GetMessageW(ct.byref(message), None, 0, 0) > 0:
    u.TranslateMessage(ct.byref(message))
    u.DispatchMessageW(ct.byref(message))
"""


class FileNameTests(unittest.TestCase):
    def test_spoken_forms(self):
        for spoken, written in (
            ("open app dot py please", "open app.py please"),
            ("Open App.py.", "Open app.py."),
            ("fix test underscore recovery dot p y and read me dot md", "fix test_recovery.py and README.md"),
            ("look at user profile dot tsx, then zyntrix core dot py", "look at userProfile.tsx, then zyntrix-core.py"),
            ("open main dot py", "open main dot py"),
            ("the dot product of a and b", "the dot product of a and b"),
            ("I like that app. Python is fun", "I like that app. Python is fun"),
        ):
            self.assertEqual(apply(spoken, NAMES), written)

    def test_close_names_leave_the_words_as_spoken(self):
        for names in (["app.py", "apps.py"], ["test_app.py", "testApp.py"]):
            for spoken in ("open app dot py", "open test app dot py"):
                self.assertEqual(apply(spoken, names), spoken)
        self.assertEqual(apply("open app dot py", ["app.py", "app.js"]), "open app.py")

    def test_a_long_list_adds_no_wait(self):
        names = [f"module_{number}_{'abcdefgh'[number % 8]}.py" for number in range(1000)] + ["zyntrix.py"]
        began = context.time.perf_counter()
        self.assertEqual(apply("open zyntrix dot py and app dot py and other dot py", ["zyntrix.py", *names]), "open zyntrix.py and app dot py and other dot py")
        self.assertLess(context.time.perf_counter() - began, .25)

    def test_names_come_from_titles_and_tabs(self):
        self.assertEqual(found_in("app.py - synthetic - Visual Studio Code"), ["app.py"])
        self.assertEqual(found_in("test_recovery.py, preview"), ["test_recovery.py"])
        self.assertEqual(found_in("Version 3.13"), [])

    def test_names_are_read_from_a_real_window(self):
        child = subprocess.Popen([sys.executable, "-c", LIST_WINDOW], stdout=subprocess.PIPE, text=True, creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            handle, files = int(child.stdout.readline()), []
            context.visible_files((handle, handle), files, seconds=20)
            self.assertEqual(files, ["main.py", "app.py", "zyntrix-core.py"])
        finally:
            child.kill()
            child.wait(5)
            child.stdout.close()

    def test_names_are_used_even_without_cleanup(self):
        result = process_text("open app dot py", Settings(cleanup_level="None"), "", Snapshot(files=["app.py"]), "Global")
        self.assertEqual(result.text, "open app.py")

    def test_names_are_collected_only_in_editors_with_nearby_text_on(self):
        here = Snapshot((1, 2), (1,))
        for wanted, process, expected in ((True, "Code", 1), (False, "Code", 0), (True, "notepad", 0)):
            started = MagicMock()
            with patch.object(context, "capture", return_value=here), patch.object(context, "visible_files", started), \
                    patch.object(context, "window_metadata", return_value=(process, "app.py")):
                ContextTask(here, Settings(context=wanted, vision_context=False)).resolve()
                for _ in range(50):
                    if started.call_count == expected:
                        break
                    context.time.sleep(.01)
            self.assertEqual(started.call_count, expected)


if __name__ == "__main__":
    unittest.main()

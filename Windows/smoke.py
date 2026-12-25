"""Synthetic desktop and frozen-package smoke check without microphone or network."""

from pathlib import Path
import ctypes as ct
from ctypes import wintypes as wt
import sys
import tempfile
import tkinter as tk
from unittest.mock import patch

import history
import letters
import notes
import settings
from branding import app_icon, register_fonts
from letters import resource_path
from lists import Changes
from onboarding import Onboarding, STEPS
from overlay import RecordingOverlay
import theme


def desktop_smoke(app_class):
    import pycaw.pycaw
    import sounddevice
    import text_unidecode
    import uiautomation
    import websocket
    user32 = ct.WinDLL("user32", use_last_error=True)
    user32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ct.c_int, ct.c_int,
                                      ct.c_int, ct.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, ct.c_void_p]
    user32.CreateWindowExW.restype = wt.HWND
    user32.DestroyWindow.argtypes = [wt.HWND]
    handle = user32.CreateWindowExW(0, "Edit", "Synthetic UI Automation fixture", 0x80000000,
                                   0, 0, 320, 100, None, None, None, None)
    assert handle
    try:
        control = uiautomation.ControlFromHandle(handle)
        assert control and control.GetRuntimeId() and not control.IsPassword
    finally:
        user32.DestroyWindow(handle)
    assert text_unidecode.unidecode("स")
    assert settings.credential_store().get_password("Notype synthetic self-test", "missing") is None
    register_fonts()
    assert app_icon() is not None
    assert resource_path("Fonts/SpecialElite-Regular.ttf").is_file()
    with tempfile.TemporaryDirectory() as folder:
        directory = Path(folder)
        with (patch.object(settings, "FILE", directory / "settings.json"),
              patch.object(history, "DIRECTORY", directory),
              patch.object(letters, "DIRECTORY", directory),
              patch.object(notes, "DIRECTORY", directory),
              patch.object(sys.modules[app_class.__module__].Microphone, "keep_ready"),
              patch.object(settings.Settings, "load", return_value=settings.Settings(
                  hold="Ctrl+Alt+F24", toggle="Ctrl+Alt+F23", paste="Ctrl+Alt+F22", languages="en, hi",
                  alert_sounds=False, auto_update_checks=False)),
              patch.object(sys.modules[app_class.__module__], "load_keys", return_value=[""] * len(settings.KEYS))):
            theme.enable_dpi()
            window = tk.Tk()
            window.withdraw()
            app = app_class(window)
            app.typewriter.sound.set(False)
            app.typewriter.new()
            app.typewriter.editor.insert("1.0", "Synthetic desktop test")
            app.typewriter.flush()
            assert app.typewriter.current.text == "Synthetic desktop test"
            assert app.typewriter.store.path.exists()
            pieces = letters.parse_composition('{"pieces":[{"type":"title","text":"Synthetic heading"},'
                                               '{"type":"table","columns":["Name"],"rows":[["Example"]]}]}')
            app.typewriter.insert_composition(pieces, "end-1c", "end-1c")
            app.typewriter.finish_feed()
            app.typewriter.flush()
            assert len(app.typewriter.current.blocks) == 2
            for page in app.tabs.tabs():
                app.tabs.select(page)
                window.update_idletasks()
            assert not app.typewriter.parent.winfo_viewable()
            overlay = RecordingOverlay(None)
            overlay.show(None, app.settings)
            for change in (overlay.process, overlay.finish, overlay.hide):
                overlay.tick()
                change()
                overlay.tick()
            with patch.object(theme, "motion_enabled", return_value=False):
                overlay.tick()
            assert not overlay.visible
            overlay.close()
            assert app.overlay.thread.is_alive() and app.overlay.handle
            dialog, accept = app.words.open(None)
            window.update_idletasks()
            dialog.destroy()
            app.words.preview([("renlo", "Wrenlow")], 0)()
            app.snippets.preview([("sign off", "Best,\nWren")], 1)()
            assert (app.settings.vocabulary, app.settings.macros) == ("renlo => Wrenlow", "sign off => Best,\\nWren")
            app.rewrites.open(0)[0].destroy()
            assert app.options["languages"].get() == "en, hi"
            app.desk.call_started("Zoom")
            window.update_idletasks()
            app.desk.prompt.close()
            app.changes = Changes(window, "Tighten", "the big file", "the file", app.beside_overlay, lambda: None)
            window.update_idletasks()
            app.close_changes()
            wizard = Onboarding(app)
            for step in range(1, len(STEPS)):
                wizard.step = step
                wizard.render()
            wizard.closed = True
            if wizard.poll_timer:
                wizard.window.after_cancel(wizard.poll_timer)
            wizard.window.destroy()
            failure = []
            def report_callback_exception(_type, error, _trace):
                failure.append(error)
                window.quit()
            window.report_callback_exception = report_callback_exception
            window.after(500, app.close)
            window.mainloop()
            if failure:
                raise failure[0]

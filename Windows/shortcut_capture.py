"""Local shortcut capture while the global shortcut service is suspended."""

import tkinter as tk
from tkinter import ttk

import theme
from theme import px
from windows_input import MOUSE, Shortcut, user32

MODIFIERS = {"Control_L": "Left Ctrl", "Control_R": "Right Ctrl", "Shift_L": "Left Shift", "Shift_R": "Right Shift",
             "Alt_L": "Left Alt", "Alt_R": "Right Alt", "Super_L": "Left Win", "Super_R": "Right Win",
             "Win_L": "Left Win", "Win_R": "Right Win"}
BUTTONS = {"middlemouse": "Middle Mouse", "mouse4": "Mouse 4", "mouse5": "Mouse 5"}
SPECIAL = {"space": "Space", "Return": "Enter", "Tab": "Tab"}


class ShortcutCapture:
    def __init__(self, parent, variable, on_close):
        self.variable = variable
        self.on_close = on_close
        self.down = set()
        self.seen = set()
        self.primary = None
        self.candidate = tk.StringVar(value=variable.get())
        self.distinguish = tk.BooleanVar(value=False)
        self.window = tk.Toplevel(parent)
        self.window.title("Record shortcut")
        self.window.transient(parent)
        self.window.configure(background=theme.PAGE)
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.window.grab_set()
        self.window.resizable(False, False)
        frame = ttk.Frame(self.window, padding=px(24, 20))
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Record shortcut", style="Heading.TLabel").pack(anchor="w")
        ttk.Label(frame, text="Press keys, or a middle or side mouse button. Esc cancels.\nA mouse button you choose stops doing its usual job in other apps.",
                  style="Hint.TLabel").pack(anchor="w", pady=px(2, 12))
        caps = theme.Keycaps(frame, self.candidate.get())
        caps.pack(padx=px(70), pady=px(24))
        self.candidate.trace_add("write", lambda *_: caps.show(self.candidate.get()))
        choice = ttk.Frame(frame)
        choice.pack(fill="x")
        ttk.Label(choice, text="Distinguish left and right modifiers").pack(side="left")
        theme.Switch(choice, self.distinguish).pack(side="right")
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=px(20, 0))
        theme.button(buttons, "Disable", self.disable).pack(side="left")
        theme.button(buttons, "Use shortcut", self.accept, "Primary.").pack(side="right")
        theme.button(buttons, "Cancel", self.close).pack(side="right", padx=px(8))
        self.window.bind("<KeyPress>", self.press)
        self.window.bind("<KeyRelease>", self.release)
        self.window.focus_force()
        self.clicked = set(BUTTONS)  # Ignore a button that is already down.
        self.watch_mouse()

    def watch_mouse(self):
        """Tk does not report side buttons on Windows, so ask Windows."""
        for button, name in BUTTONS.items():
            if not user32.GetAsyncKeyState(MOUSE[button]) & 0x8000:
                self.clicked.discard(button)
            elif button not in self.clicked:
                self.clicked.add(button)
                if not self.down:
                    self.seen.clear()
                self.primary = name
                self.display()
        self.mouse_timer = self.window.after(15, self.watch_mouse)

    def display(self):
        modifiers = sorted(self.seen, key=lambda name: (name.split()[-1], name))
        if self.primary and not self.distinguish.get():
            modifiers = list(dict.fromkeys(name.split()[-1] for name in modifiers))
        parts = modifiers + ([self.primary] if self.primary else [])
        candidate = "+".join(parts)
        try:
            if candidate and Shortcut.parse(candidate):
                self.candidate.set(candidate)
        except ValueError:
            pass

    def press(self, event):
        if event.keysym == "Escape":
            self.close()
            return "break"
        if not self.down:
            self.seen.clear()
            self.primary = None
        if event.keysym in MODIFIERS:
            self.down.add(event.keysym)
            self.seen.add(MODIFIERS[event.keysym])
            self.display()
        else:
            name = SPECIAL.get(event.keysym, event.keysym.upper())
            if len(name) == 1 and name.isalnum() or name in SPECIAL.values() or name.startswith("F"):
                self.primary = name
                self.down.add(event.keysym)
                self.display()
        return "break"

    def release(self, event):
        self.down.discard(event.keysym)
        return "break"

    def accept(self):
        self.variable.set(self.candidate.get())
        self.close()

    def disable(self):
        self.variable.set("Disabled")
        self.close()

    def close(self):
        self.window.after_cancel(self.mouse_timer)
        self.window.destroy()
        self.on_close()

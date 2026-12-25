"""First-run setup for the Windows equivalents of Notype's setup steps."""

import os
import queue
import threading
import tkinter as tk
from tkinter import ttk, messagebox
from tkinter.font import Font
import webbrowser

from PIL import ImageTk
import sounddevice as sd

from flow import Flow
from provider import ProviderError, models
import theme
from theme import INK, NIGHT, NIGHT_LINE, NIGHT_SOFT, NIGHT_TEXT, PAGE, SANS, TYPE, px
from windows_input import Hotkey, get_shortcuts

STEPS = ("Welcome", "API key", "Microphone", "Text insertion", "Window context", "Hold to talk",
         "Tap to toggle", "Paste Again", "Edit Mode", "Vocabulary", "Launch at login",
         "Recording overlay", "Meetings", "Test dictation", "Ready")


class Checklist(tk.Canvas):
    """The numbered steps, with a marker that glides to the current one and ticks for finished ones."""

    def __init__(self, parent):
        self.row = px(33)
        width = px(212)
        super().__init__(parent, width=width, background=NIGHT, highlightthickness=0, height=self.row * len(STEPS) + px(80))
        self.create_window(px(18), px(32), window=theme.Mark(self, NIGHT, NIGHT_TEXT), anchor="w")
        self.top = px(64)
        size = (width - px(20), self.row - px(2), px(15))
        self.pill_photo = ImageTk.PhotoImage(theme.flatten(theme.rounded(*size, NIGHT_LINE), NIGHT), master=parent)
        self.pill = self.create_image(px(10), self.top, image=self.pill_photo, anchor="nw")
        dot = px(18)
        self.dots = [ImageTk.PhotoImage(theme.flatten(theme.rounded(dot, dot, dot // 2, fill, edge, px(1.5)), ground), master=parent)
                     for fill, edge, ground in ((NIGHT, "#7d7668", NIGHT), (NIGHT_LINE, PAGE, NIGHT_LINE), (PAGE, PAGE, NIGHT))]
        self.rows = []
        for index, name in enumerate(STEPS):
            y = self.top + index * self.row + self.row // 2
            self.rows.append((self.create_image(px(30), y, image=self.dots[0]),
                              self.create_text(px(30), y, text="\ue73e", font=(theme.ICONS, 7), fill=INK, state="hidden"),
                              self.create_text(px(48), y, text=name, font=(SANS, 10), fill=NIGHT_SOFT, anchor="w")))
        self.cancel = None

    def move(self, step):
        for index, (dot, tick, name) in enumerate(self.rows):
            self.itemconfigure(dot, image=self.dots[2 if index < step else 1 if index == step else 0])
            self.itemconfigure(tick, state="normal" if index < step else "hidden")
            self.itemconfigure(name, fill=NIGHT_TEXT if index <= step else NIGHT_SOFT)
        if self.cancel:
            self.cancel()
        start, end = self.coords(self.pill)[1], self.top + step * self.row
        self.cancel = theme.animate(self, 240, lambda progress: self.coords(self.pill, px(10), round(start + (end - start) * progress)))


class WelcomeTypewriter(tk.Canvas):
    """The carriage slides in and types a word, as in the Mac setup."""

    def __init__(self, parent, desk, word="Welcome"):
        super().__init__(parent, height=px(150), background=PAGE, highlightthickness=0)
        self.desk, self.word, self.typed = desk, word, 0
        self.font = Font(self, family=TYPE, size=40)
        self.capsule_photo = ImageTk.PhotoImage(desk.capsule_image(), master=self)
        self.letters = self.create_text(0, px(48), text="", font=self.font, fill=INK, anchor="w")
        self.bind("<Configure>", self.begin)

    def begin(self, event):
        self.unbind("<Configure>")
        self.rail_photo = ImageTk.PhotoImage(self.desk.rail_image(event.width, PAGE), master=self)
        self.left = (event.width - self.font.measure(self.word)) // 2
        self.coords(self.letters, self.left, px(48))
        rail = self.create_image(-event.width, px(80), image=self.rail_photo, anchor="nw")
        self.capsule = self.create_image(0, px(112), image=self.capsule_photo)
        self.tag_raise(self.letters)

        def slide(progress):
            offset = round(event.width * (progress - 1))
            self.coords(rail, offset, px(80))
            self.coords(self.capsule, offset + self.left, px(112))
        theme.animate(self, 520, slide, self.type_next)

    def type_next(self):
        if self.typed == len(self.word) or not self.winfo_exists():
            return
        self.typed += 1 if theme.motion_enabled() else len(self.word) - self.typed
        text = self.word[:self.typed]
        self.itemconfigure(self.letters, text=text)
        start, end = self.coords(self.capsule)[0], self.left + self.font.measure(text)
        theme.animate(self, 120, lambda progress: self.coords(self.capsule, round(start + (end - start) * progress), px(112)),
                      self.type_next)


class Onboarding:
    def __init__(self, app):
        self.app = app
        self.step = self.shown = 0
        self.closed = False
        self.mic_capture = None
        self.responses = queue.Queue()
        self.window = tk.Toplevel(app.root)
        self.window.title("Welcome to Notype")
        theme.size_window(self.window, (880, 620), (800, 600))
        self.window.configure(background=PAGE)
        self.window.protocol("WM_DELETE_WINDOW", self.finish)
        self.window.transient(app.root)
        app.hotkey.close()
        self.flow = Flow(self.window)
        self.checklist = Checklist(self.window)
        self.checklist.pack(side="left", fill="y")
        right = ttk.Frame(self.window, padding=px(36, 26, 32, 24))
        right.pack(side="left", fill="both", expand=True)
        footer = ttk.Frame(right)
        footer.pack(side="bottom", fill="x", pady=px(14, 0))
        theme.button(footer, "Skip setup", self.finish).pack(side="left")
        self.next_button = theme.button(footer, "Continue", self.next, "Primary.")
        self.next_button.pack(side="right")
        self.back_button = theme.button(footer, "Back", self.back)
        self.back_button.pack(side="right", padx=px(8))
        stage = ttk.Frame(right)
        stage.pack(fill="both", expand=True)
        self.content = ttk.Frame(stage)
        self.content.place(x=0, y=0, relwidth=1, relheight=1)
        self.build()
        self.poll_timer = self.window.after(100, self.poll)

    def label(self, text, title=False):
        if title:
            theme.headline(self.content, text, 50).pack(anchor="w", pady=px(0, 10))
        else:
            theme.wrapped(self.content, text).pack(fill="x", pady=px(0, 12))

    def card(self):
        return theme.Card(self.content)

    def check(self, card, text, name, hint=None):
        card.switch(text, self.app.options[name], hint)

    def entry(self, card, text, variable, secret=False):
        card.row(text).add(theme.entry(card, variable, show="•" if secret else "", width=32))

    def action(self, text, command):
        theme.button(self.content, text, command).pack(anchor="w", pady=px(0, 8))

    def render(self):
        self.flow.run(self.content.master, self.build, 1 if self.step >= self.shown else -1)

    def build(self):
        for child in self.content.winfo_children():
            child.destroy()
        self.checklist.move(self.step)
        self.shown = self.step
        self.back_button.configure(state="disabled" if self.step == 0 else "normal")
        self.next_button.configure(text="Finish" if self.step == len(STEPS) - 1 else "Continue")
        name = STEPS[self.step]
        if self.step:
            self.label(name, title=True)
        if name == "Welcome":
            WelcomeTypewriter(self.content, self.app.typewriter).pack(fill="x", pady=px(20, 26))
            self.label("Stop typing. *Start talking.*", title=True)
            self.label("Speak naturally, and Notype puts polished text into the application you are using. There is no Notype server or subscription.")
            self.label("Let's configure your microphone, AI providers and dictation shortcuts.")
        elif name == "API key":
            self.label("Get a free Groq API key, or use an OpenAI-compatible speech provider of your choice.")
            card = self.card()
            self.entry(card, "Speech API key", self.app.keys[0], True)
            self.check(card, "Remember API keys", "remember_keys", "Stored in Windows Credential Manager.")
            self.entry(card, "Speech API base URL", self.app.options["transcription_url"])
            self.entry(card, "Cleanup API base URL", self.app.options["cleanup_url"])
            row = ttk.Frame(self.content)
            row.pack(fill="x")
            theme.button(row, "Get a free Groq key", lambda: webbrowser.open("https://console.groq.com/keys")).pack(side="left")
            theme.button(row, "Validate speech provider", self.validate_key).pack(side="left", padx=px(8))
            self.validation = theme.wrapped(self.content)
            self.validation.pack(fill="x", pady=px(10))
        elif name == "Microphone":
            self.label("Windows controls microphone access. Allow desktop applications to use your microphone in Settings.")
            devices = ["Default", *self.app.microphone_names()]
            card = self.card()
            card.row("Input device").add(theme.combobox(card, self.app.options["microphone"], devices, state="readonly", width=30))
            row = card.row("Windows access")
            row.add(theme.button(card, "Open privacy settings", lambda: os.startfile("ms-settings:privacy-microphone")))
            row = card.row("Test microphone", "The recording is discarded and never uploaded.")
            row.add(theme.button(card, "Test", self.test_microphone))
            self.mic_status = theme.wrapped(self.content)
            self.mic_status.pack(fill="x", pady=px(0, 8))
            self.label("The selected microphone can be changed from General settings at any time.")
        elif name == "Text insertion":
            self.label("Your text appears where your cursor is, in almost any app. Apps that run as administrator do not allow this. There, copy the text from Notype instead.")
            self.check(self.card(), "Return to the original field", "original_field", "Keep dictation attached to where you started.")
        elif name == "Window context":
            self.label("Context can improve names and technical terms. You choose whether nearby text and screenshots may be sent to your configured model.")
            card = self.card()
            self.check(card, "Allow nearby text context", "context")
            self.check(card, "Allow active-window screenshots", "vision_context")
            self.check(card, "Allow desktop screenshot fallback", "desktop_fallback")
        elif name in ("Hold to talk", "Tap to toggle", "Paste Again"):
            option = {"Hold to talk": "hold", "Tap to toggle": "toggle", "Paste Again": "paste"}[name]
            self.label({"hold": "Hold the shortcut while talking. Release it when you are done.",
                        "toggle": "Press once to start recording, and again to stop.",
                        "paste": "Send the most recent successful dictation again."}[option])
            card = self.card()
            row = card.row("Shortcut", "For example Ctrl+Alt+Space.")
            row.add(theme.button(card, "Record", lambda: self.app.record_shortcut(option, self.window)))
            row.add(theme.entry(card, self.app.options[option], width=24))
            if option == "hold":
                self.check(card, "Double-tap to lock", "double_tap", "Double-tap to keep recording hands-free.")
        elif name == "Edit Mode":
            self.label("Highlight text and dictate a request such as “make this shorter” to transform it.")
            card = self.card()
            self.check(card, "Enable Edit Mode", "edit_mode")
            card.row("Edit invocation").add(theme.combobox(card, self.app.options["edit_style"], ("Automatic", "Manual"), state="readonly", width=16))
        elif name == "Vocabulary":
            self.label("Add names, abbreviations, and project-specific words that Notype should recognize, one per line.")
            self.vocabulary = theme.text(self.content, 8)
            self.vocabulary.insert("1.0", self.app.settings.vocabulary)
            self.vocabulary.master.pack(fill="both", expand=True)
        elif name == "Launch at login":
            self.label("Keep Notype available in the Windows notification area when you sign in.")
            self.check(self.card(), "Launch Notype at sign-in", "launch_at_login")
        elif name == "Recording overlay":
            self.label("Choose the recording indicator that appears while dictating. Notch hangs from the top of the screen; Pill and Compact sit above the taskbar.")
            card = self.card()
            self.check(card, "Show the recording overlay", "show_overlay")
            card.row("Style").add(theme.combobox(card, self.app.options["overlay_style"], ("Notch", "Pill", "Compact"), state="readonly", width=16))
            self.check(card, "Show recording timer", "show_timer")
        elif name == "Meetings":
            self.label("Notype can write the notes for your calls, and tell you before a meeting starts. It never records unless you say so.")
            card = self.card()
            self.check(card, "Offer to take notes when a call starts", "detect_calls")
            row = card.row("Google Calendar", "Choose your calendar there and copy its “Secret address in iCal format”.")
            row.add(theme.button(card, "Open", lambda: self.app.desk.await_link("https://calendar.google.com/calendar/u/0/r/settings")))
            self.label("Outlook and other calendars are in Settings, Meetings.")
        elif name == "Test dictation":
            self.label("Use your configured shortcut to dictate a short sentence. Your test result will appear here instead of being sent to another application.")
            card = self.card()
            for text, option in (("Hold to talk", "hold"), ("Tap to toggle", "toggle")):
                card.row(text).add(theme.Keycaps(card, self.app.options[option].get()))
            self.test_result = tk.StringVar(value="Press Enable test to register your shortcuts.")
            theme.wrapped(self.content, textvariable=self.test_result).pack(fill="x", pady=px(0, 12))
            self.action("Enable test", self.enable_test)
        else:
            self.label("Your desk is ready.")
            self.label("Use your global shortcuts from any application, or open Letters to dictate into the typewriter.")
            card = self.card()
            for text, option in (("Hold to talk", "hold"), ("Tap to toggle", "toggle"), ("Paste again", "paste")):
                card.row(text).add(theme.Keycaps(card, self.app.options[option].get()))

    def preserve_step(self):
        if self.mic_capture:
            messagebox.showinfo("Notype", "Wait for the local microphone test to finish.", parent=self.window)
            return False
        if STEPS[self.step] == "Vocabulary":
            try:
                self.app.save_words(self.vocabulary.get("1.0", "end-1c"))
            except ValueError as error:
                messagebox.showerror("Notype", str(error), parent=self.window)
                return False
        if STEPS[self.step] == "Test dictation":
            if self.app.recorder or self.app.processing:
                messagebox.showinfo("Notype", "Finish your test recording before continuing.", parent=self.window)
                return False
            self.app.setup_testing = None
            self.app.hotkey.close()
        return True

    def test_microphone(self):
        if self.mic_capture:
            return
        try:
            self.mic_capture = self.app.microphone.start(self.app.options["microphone"].get())
            self.mic_status.configure(text="Testing microphone…")
            self.window.after(700, self.finish_microphone_test)
        except (sd.PortAudioError, ValueError):
            self.mic_status.configure(text="Could not open the selected microphone.")

    def finish_microphone_test(self):
        capture, self.mic_capture = self.mic_capture, None
        if capture:
            try:
                capture.stop()  # The test recording is discarded and is never uploaded.
                self.mic_status.configure(text="Microphone is available.")
            except sd.PortAudioError:
                self.mic_status.configure(text="Could not finish the microphone test.")

    def next(self):
        if not self.preserve_step():
            return
        if self.step == len(STEPS) - 1:
            self.finish()
        else:
            self.step += 1
            self.render()

    def back(self):
        if self.step and self.preserve_step():
            self.step -= 1
            self.render()

    def validate_key(self):
        key = self.app.keys[0].get().strip()
        base = self.app.options["transcription_url"].get()
        self.validation.configure(text="Checking provider…")
        def test():
            try:
                models(key, base)
                self.responses.put("Provider connection successful.")
            except (ProviderError, ValueError):
                self.responses.put("Could not validate the provider. Check the API key and URL.")
        threading.Thread(target=test, daemon=True).start()

    def poll(self):
        if self.closed:
            return
        try:
            message = self.responses.get_nowait()
            if STEPS[self.step] == "API key":
                self.validation.configure(text=message)
        except queue.Empty:
            pass
        self.poll_timer = self.window.after(100, self.poll)

    def enable_test(self):
        if not self.app.save():
            return
        self.app.hotkey.close()
        self.app.shortcuts = get_shortcuts(self.app.settings)
        self.app.hotkey = Hotkey(self.app.messages, self.app.shortcuts)
        self.app.setup_testing = self.test_result
        self.test_result.set("Start a dictation with your shortcut.")

    def finish(self):
        if self.closed or not self.preserve_step():
            return
        self.app.options["completed_setup"].set(True)
        if not self.app.save():
            self.app.options["completed_setup"].set(False)
            return
        self.app.hotkey.close()
        self.app.hotkey = Hotkey(self.app.messages, self.app.shortcuts)
        self.app.setup_testing = None
        self.closed = True
        if self.poll_timer:
            self.window.after_cancel(self.poll_timer)
        self.flow.finish()
        self.window.destroy()
        self.app.show()

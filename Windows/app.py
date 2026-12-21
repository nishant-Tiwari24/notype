"""Notype's Windows desktop application and dictation pipeline."""

from dataclasses import replace
import hashlib
import os
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import webbrowser

import sounddevice as sd
from PIL import Image, ImageDraw
import pystray

from context import Snapshot, capture, insertion_target
from provider import ProviderError, cleanup, transcribe, wav_bytes
from settings import Settings, load_keys, save_keys
from windows_input import (Hotkey, SingleInstance, get_shortcuts, modifiers_released,
                           native_field, replace_native, type_text)

MAX_RECORDING_MS = 120_000
BACKGROUND = "#f8f7f4"
INK = "#22231f"
ACCENT = "#547354"


class Recorder:
    def __init__(self, device):
        self.chunks = []
        self.overflow = False
        self.rate = int(sd.query_devices(device=device, kind="input")["default_samplerate"])
        self.stream = sd.RawInputStream(device=device, samplerate=self.rate, channels=1,
                                        dtype="int16", callback=self.receive)
        try:
            self.stream.start()
        except Exception:
            self.stream.close()
            raise

    def receive(self, data, frames, time, status):
        self.overflow |= bool(status.input_overflow)
        self.chunks.append(bytes(data))

    def stop(self):
        try:
            self.stream.stop()
        finally:
            self.stream.close()
        return wav_bytes(b"".join(self.chunks), self.rate)


def tray_image(state):
    image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    color = {"recording": "#c95a50", "processing": "#bf912f"}.get(state, ACCENT)
    draw.rounded_rectangle((1, 1, 62, 62), radius=15, fill=color)
    for index, height in enumerate((15, 27, 37, 26, 15)):
        x = 12 + index * 8
        draw.rounded_rectangle((x, 32 - height // 2, x + 4, 32 + height // 2), radius=2, fill="white")
    return image


class Notype:
    def __init__(self, root, instance=None):
        self.root = root
        self.instance = instance
        self.messages = queue.Queue()
        self.settings = Settings.load()
        try:
            keys = load_keys(self.settings)
        except Exception:
            keys = [os.environ.get("GROQ_API_KEY", ""), ""]
        self.keys = [tk.StringVar(value=key) for key in keys]
        self.options = {}
        self.recorder = None
        self.processing = False
        self.mode = None
        self.timer = None
        self.release_timer = None
        self.last_text = ""
        self.history = []
        self.writer_target = None
        self.writer_path = None
        self.status = tk.StringVar(value="Ready to dictate")
        self.detail = tk.StringVar(value="Use your shortcut from any application.")
        root.title("Notype")
        root.geometry("740x670")
        root.minsize(650, 590)
        root.configure(background=BACKGROUND)
        root.protocol("WM_DELETE_WINDOW", self.hide)
        self.style = ttk.Style()
        self.style.theme_use("clam")
        self.style.configure("TFrame", background=BACKGROUND)
        self.style.configure("TLabel", background=BACKGROUND, foreground=INK, font=("Segoe UI", 10))
        self.style.configure("TCheckbutton", background=BACKGROUND, foreground=INK, font=("Segoe UI", 10))
        self.style.configure("TButton", padding=(11, 8), font=("Segoe UI", 10))
        self.style.configure("TNotebook", background=BACKGROUND, borderwidth=0)
        self.style.configure("TNotebook.Tab", padding=(16, 9), font=("Segoe UI", 10))
        self.style.configure("Title.TLabel", font=("Segoe UI", 28, "bold"))
        self.style.configure("Heading.TLabel", font=("Segoe UI", 14, "bold"))
        self.style.configure("Status.TLabel", font=("Segoe UI", 18, "bold"), foreground=ACCENT)
        self.build_ui()

        try:
            self.shortcuts = get_shortcuts(self.settings)
        except ValueError:
            self.shortcuts = get_shortcuts(Settings())
        self.hotkey = Hotkey(self.messages, self.shortcuts)
        self.tray = pystray.Icon("Notype", tray_image("ready"), "Notype — Ready", pystray.Menu(
            pystray.MenuItem("Open Notype", lambda: self.messages.put(("show", None)), default=True),
            pystray.MenuItem("Quit", lambda: self.messages.put(("quit", None))),
        ))
        threading.Thread(target=self.tray.run, daemon=True).start()
        self.root.after(40, self.poll)

    def build_ui(self):
        header = ttk.Frame(self.root, padding=(24, 18, 24, 12))
        header.pack(fill="x")
        ttk.Label(header, text="Notype", style="Title.TLabel").pack(anchor="w")
        ttk.Label(header, text="Stop typing. Start talking.").pack(anchor="w")
        tabs = ttk.Notebook(self.root)
        tabs.pack(fill="both", expand=True, padx=24)
        home = self.tab(tabs, "Dictation")
        general = self.tab(tabs, "General")
        providers = self.tab(tabs, "Providers")
        words = self.tab(tabs, "Vocabulary & cleanup")
        writing = self.tab(tabs, "Writing desk")

        ttk.Label(home, textvariable=self.status, style="Status.TLabel").pack(anchor="w", pady=(8, 4))
        ttk.Label(home, textvariable=self.detail, wraplength=610).pack(anchor="w", pady=(0, 16))
        self.shortcut_label = ttk.Label(home, text="")
        self.shortcut_label.pack(anchor="w", pady=(0, 15))
        self.refresh_shortcut_label()
        ttk.Label(home, text="Latest transcript", style="Heading.TLabel").pack(anchor="w", pady=(3, 5))
        self.transcript = tk.Text(home, height=7, wrap="word", font=("Segoe UI", 11),
                                  borderwidth=1, relief="solid", padx=12, pady=10)
        self.transcript.pack(fill="both", expand=True)
        actions = ttk.Frame(home)
        actions.pack(fill="x", pady=(8, 12))
        ttk.Button(actions, text="Copy", command=self.copy).pack(side="left")
        ttk.Button(actions, text="Clear", command=self.clear).pack(side="left", padx=8)
        ttk.Button(actions, text="Minimize to tray", command=self.hide).pack(side="right")
        ttk.Label(home, text="Session history").pack(anchor="w")
        self.history_list = tk.Listbox(home, height=3, font=("Segoe UI", 10), relief="solid", borderwidth=1)
        self.history_list.pack(fill="x", pady=(4, 0))
        self.history_list.bind("<<ListboxSelect>>", self.select_history)

        self.entry(general, "Hold to talk", "hold")
        self.entry(general, "Tap to toggle", "toggle")
        self.entry(general, "Paste Again", "paste")
        self.combo(general, "Hold cleanup", "hold_cleanup", ("Global", "Exact wording", "Cleanup"))
        self.combo(general, "Toggle cleanup", "toggle_cleanup", ("Global", "Exact wording", "Cleanup"))
        self.check(general, "Double-tap hold shortcut to lock recording", "double_tap")
        self.check(general, "Preserve exact wording", "exact")
        self.check(general, "Insert into the original field when it is still available", "original_field")
        self.check(general, "Enable Edit Mode for selected text", "edit_mode")
        self.check(general, "Allow nearby text context to be sent for cleanup", "context")
        devices = ["Default"]
        try:
            devices += [f"{index}: {device['name']}" for index, device in enumerate(sd.query_devices())
                        if device["max_input_channels"] > 0]
        except sd.PortAudioError:
            pass
        self.combo(general, "Microphone", "microphone", devices)

        ttk.Label(providers, text="Speech to text", style="Heading.TLabel").pack(anchor="w", pady=(4, 8))
        self.entry(providers, "API base URL", "transcription_url")
        self.entry(providers, "Model", "transcription_model")
        self.key_entry(providers, "API key", self.keys[0])
        ttk.Label(providers, text="Text cleanup & editing", style="Heading.TLabel").pack(anchor="w", pady=(16, 8))
        self.entry(providers, "API base URL", "cleanup_url")
        self.entry(providers, "Model", "cleanup_model")
        self.key_entry(providers, "API key (optional, uses the speech key for the same URL)", self.keys[1])
        self.check(providers, "Remember API keys in Windows Credential Manager", "remember_keys")
        ttk.Button(providers, text="Get a free Groq API key", command=lambda: webbrowser.open(
            "https://console.groq.com/keys")).pack(anchor="w", pady=(12, 0))
        ttk.Label(providers, text="Audio and enabled text-processing inputs go directly to your configured providers.",
                  wraplength=580).pack(anchor="w", pady=(10, 0))

        self.entry(words, "Output language (blank preserves the spoken language)", "language")
        ttk.Label(words, text="Custom vocabulary", style="Heading.TLabel").pack(anchor="w", pady=(14, 5))
        ttk.Label(words, text="Add names and terms, one per line.").pack(anchor="w")
        self.vocabulary = tk.Text(words, height=6, font=("Segoe UI", 10), wrap="word", padx=8, pady=6)
        self.vocabulary.insert("1.0", self.settings.vocabulary)
        self.vocabulary.pack(fill="both", expand=True, pady=(5, 8))
        ttk.Label(words, text="Custom cleanup prompt", style="Heading.TLabel").pack(anchor="w", pady=(8, 5))
        self.prompt = tk.Text(words, height=5, font=("Segoe UI", 10), wrap="word", padx=8, pady=6)
        self.prompt.insert("1.0", self.settings.prompt)
        self.prompt.pack(fill="both", expand=True)

        ttk.Label(writing, text="Writing desk", style="Heading.TLabel").pack(anchor="w", pady=(5, 5))
        ttk.Label(writing, text="Write or dictate freely. Your draft stays here until you save it.",
                  wraplength=600).pack(anchor="w", pady=(0, 10))
        self.writer = tk.Text(writing, wrap="word", undo=True, font=("Georgia", 13),
                              padx=16, pady=14, relief="solid", borderwidth=1)
        self.writer.pack(fill="both", expand=True)
        self.writer.edit_modified(False)
        writing_actions = ttk.Frame(writing)
        writing_actions.pack(fill="x", pady=(10, 0))
        ttk.Button(writing_actions, text="New", command=self.new_writing).pack(side="left")
        ttk.Button(writing_actions, text="Open…", command=self.open_writing).pack(side="left", padx=8)
        ttk.Button(writing_actions, text="Save…", command=self.save_writing).pack(side="right")

        footer = ttk.Frame(self.root, padding=(24, 12, 24, 17))
        footer.pack(fill="x")
        ttk.Label(footer, text="Free · Local settings · No Notype server").pack(side="left")
        ttk.Button(footer, text="Save settings", command=self.save).pack(side="right")
        ttk.Button(footer, text="Quit", command=self.close).pack(side="right", padx=(0, 8))

    def tab(self, tabs, title):
        page = ttk.Frame(tabs, padding=15)
        tabs.add(page, text=title)
        return page

    def entry(self, parent, label, name):
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=4)
        ttk.Label(row, text=label).pack(side="left")
        variable = tk.StringVar(value=getattr(self.settings, name))
        self.options[name] = variable
        ttk.Entry(row, textvariable=variable, width=30).pack(side="right", fill="x", expand=True, padx=(14, 0))

    def combo(self, parent, label, name, values):
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=4)
        ttk.Label(row, text=label).pack(side="left")
        variable = tk.StringVar(value=getattr(self.settings, name))
        self.options[name] = variable
        ttk.Combobox(row, textvariable=variable, values=values, state="readonly", width=29).pack(side="right")

    def check(self, parent, label, name):
        variable = tk.BooleanVar(value=getattr(self.settings, name))
        self.options[name] = variable
        ttk.Checkbutton(parent, text=label, variable=variable).pack(anchor="w", pady=3)

    def key_entry(self, parent, label, variable):
        ttk.Label(parent, text=label).pack(anchor="w", pady=(6, 2))
        ttk.Entry(parent, textvariable=variable, show="•").pack(fill="x")

    def refresh_shortcut_label(self):
        self.shortcut_label.configure(text=f"Hold  {self.settings.hold}     ·     Toggle  {self.settings.toggle}\n"
                                          f"Paste Again  {self.settings.paste}")

    def save(self):
        if self.recorder or self.processing:
            messagebox.showinfo("Notype", "Finish the current dictation before saving settings.")
            return
        settings = replace(self.settings, **{name: variable.get() for name, variable in self.options.items()},
                           vocabulary=self.vocabulary.get("1.0", "end-1c"),
                           prompt=self.prompt.get("1.0", "end-1c"))
        try:
            settings.validate()
            shortcuts = get_shortcuts(settings)
            save_keys(settings.remember_keys, [key.get().strip() for key in self.keys])
            settings.save()
        except ValueError as error:
            messagebox.showerror("Notype", str(error))
            return
        except Exception:
            messagebox.showerror("Notype", "Could not save preferences or credentials.")
            return
        self.settings = settings
        self.refresh_shortcut_label()
        if shortcuts != self.shortcuts:
            self.hotkey.close()
            self.shortcuts = shortcuts
            self.hotkey = Hotkey(self.messages, shortcuts)
        self.set_status("Ready to dictate", "Settings saved.")

    def set_status(self, title, detail, state="ready"):
        self.status.set(title)
        self.detail.set(detail)
        self.tray.icon = tray_image(state)
        self.tray.title = "Notype — " + title

    def hide(self):
        self.root.withdraw()

    def show(self):
        self.root.deiconify()
        self.root.lift()

    def clear(self):
        self.transcript.delete("1.0", "end")
        self.last_text = ""
        self.history.clear()
        self.history_list.delete(0, "end")

    def copy(self):
        text = self.transcript.get("1.0", "end-1c")
        if text:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)

    def select_history(self, _event):
        selected = self.history_list.curselection()
        if selected:
            self.last_text = self.history[selected[0]]
            self.transcript.delete("1.0", "end")
            self.transcript.insert("1.0", self.last_text)

    def writer_focused(self):
        return self.writer.focus_displayof() == self.writer

    def writer_state(self):
        text = self.writer.get("1.0", "end-1c")
        indexes = self.writer.tag_ranges("sel")
        start, end = (str(indexes[0]), str(indexes[1])) if indexes else (self.writer.index("insert"),) * 2
        digest = hashlib.sha256(text.encode()).hexdigest()
        return digest, start, end

    def writer_snapshot(self, settings):
        self.writer_target = self.writer_state()
        _, start, end = self.writer_target
        selection = self.writer.get(start, end) if settings.edit_mode else ""
        nearby = self.writer.get(f"{start} -800c", f"{end} +800c")[:1600] if settings.context else ""
        return Snapshot(selected=selection[:8000], nearby=nearby)

    def write_to_desk(self, text):
        if not self.writer_target or self.writer_state() != self.writer_target:
            return False
        _, start, end = self.writer_target
        self.writer.edit_separator()
        self.writer.delete(start, end)
        self.writer.insert(start, text)
        self.writer.edit_separator()
        return True

    def discard_writing(self):
        return not self.writer.edit_modified() or messagebox.askyesno(
            "Notype", "Discard the unsaved changes in your writing desk?")

    def new_writing(self):
        if self.discard_writing():
            self.writer.delete("1.0", "end")
            self.writer.edit_reset()
            self.writer.edit_modified(False)
            self.writer_path = None

    def open_writing(self):
        if not self.discard_writing():
            return
        filename = filedialog.askopenfilename(filetypes=[("Text documents", "*.txt"), ("All files", "*.*")])
        if filename:
            try:
                text = Path(filename).read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                messagebox.showerror("Notype", "Could not open the selected UTF-8 document.")
                return
            self.writer.delete("1.0", "end")
            self.writer.insert("1.0", text)
            self.writer.edit_reset()
            self.writer.edit_modified(False)
            self.writer_path = Path(filename)

    def save_writing(self):
        filename = self.writer_path or filedialog.asksaveasfilename(defaultextension=".txt",
                                                                    filetypes=[("Text documents", "*.txt")])
        if filename:
            try:
                Path(filename).write_text(self.writer.get("1.0", "end-1c"), encoding="utf-8")
            except (OSError, UnicodeError):
                messagebox.showerror("Notype", "Could not save this document.")
                return
            self.writer_path = Path(filename)
            self.writer.edit_modified(False)

    def start(self, mode, target):
        settings = replace(self.settings)
        try:
            settings.validate()
        except ValueError as error:
            self.set_status("Settings need attention", str(error))
            return
        speech_key, cleanup_key = [key.get().strip() for key in self.keys]
        if settings.transcription_url == "https://api.groq.com/openai/v1" and not speech_key:
            self.set_status("API key required", "Enter your Groq API key on the Providers tab.")
            self.show()
            return
        if settings.cleanup_url == settings.transcription_url and not cleanup_key:
            cleanup_key = speech_key
        self.writer_target = None
        if target is None and self.writer_focused():
            self.snapshot = self.writer_snapshot(settings)
        else:
            self.snapshot = capture(target, settings.context, settings.edit_mode, settings.original_field)
        if self.snapshot.password:
            self.set_status("Protected field", "Dictation is disabled in password fields.")
            return
        try:
            device = None if settings.microphone == "Default" else int(settings.microphone.split(":", 1)[0])
            self.recorder = Recorder(device)
        except (sd.PortAudioError, ValueError):
            self.set_status("Microphone unavailable", "Check the selected microphone and Windows microphone access.")
            return
        self.mode = mode
        self.session = (settings, speech_key, cleanup_key, self.snapshot,
                        settings.hold_cleanup if mode == "hold" else settings.toggle_cleanup)
        self.set_status("Recording", "Release the hold shortcut or press toggle to finish.", "recording")
        self.timer = self.root.after(MAX_RECORDING_MS, self.finish)

    def hold(self, target):
        if self.processing:
            return
        if self.release_timer is not None:
            self.root.after_cancel(self.release_timer)
            self.release_timer = None
            self.mode = "locked"
            self.set_status("Recording locked", "Press the hold or toggle shortcut again to finish.", "recording")
        elif self.recorder is None:
            self.start("hold", target)
        elif self.mode == "locked":
            self.finish()

    def toggle(self, target):
        if self.processing:
            return
        if self.recorder is None:
            self.start("toggle", target)
        elif self.mode == "hold":
            self.mode = "locked"
            if self.release_timer is not None:
                self.root.after_cancel(self.release_timer)
                self.release_timer = None
            self.set_status("Recording locked", "Press toggle or hold again to finish.", "recording")
        else:
            self.finish()

    def check_hold(self):
        if self.recorder is None or self.mode != "hold" or self.release_timer is not None:
            return
        if self.shortcuts["toggle"].pressed():
            self.toggle(None)
        elif not self.shortcuts["hold"].pressed():
            if self.session[0].double_tap:
                self.release_timer = self.root.after(260, self.finish)
            else:
                self.finish()

    def finish(self):
        if self.recorder is None:
            return
        for timer in (self.timer, self.release_timer):
            if timer is not None:
                self.root.after_cancel(timer)
        self.timer = self.release_timer = None
        recorder, self.recorder = self.recorder, None
        self.mode = None
        self.processing = True
        self.set_status("Transcribing", "Processing your recording…", "processing")
        threading.Thread(target=self.process, args=(recorder, *self.session), daemon=True).start()
        self.session = None

    def process(self, recorder, settings, speech_key, cleanup_key, snapshot, preference):
        try:
            audio = recorder.stop()
            if recorder.overflow:
                raise ProviderError("Microphone input overflowed. Please record again.")
            if len(audio) <= 44:
                raise ProviderError("No audio was captured.")
            text = transcribe(audio, speech_key, settings.transcription_url, settings.transcription_model)
        except (ProviderError, sd.PortAudioError, ValueError) as error:
            message = str(error) if isinstance(error, ProviderError) else "Could not finish recording."
            self.messages.put(("error", message))
            return
        exact = settings.exact if preference == "Global" else preference == "Exact wording"
        edit = settings.edit_mode and bool(snapshot.selected)
        warning = ""
        if text and (edit or not exact or settings.language):
            try:
                text = cleanup(text, cleanup_key, settings.cleanup_url, settings.cleanup_model,
                               vocabulary=settings.vocabulary, context=snapshot.nearby,
                               language=settings.language, custom_prompt=settings.prompt,
                               selection=snapshot.selected if edit else "", exact=exact)
            except ProviderError:
                if edit:
                    self.messages.put(("error", "Edit failed. Your selected text was left intact."))
                    return
                warning = "Cleanup failed. Using raw transcription. "
        self.messages.put(("result", (text, warning, snapshot, edit, settings.original_field)))

    def insert(self, text, warning, snapshot, edit, original_field, attempts=25):
        if not modifiers_released() and attempts:
            self.root.after(40, self.insert, text, warning, snapshot, edit, original_field, attempts - 1)
            return
        target = None if self.writer_target else insertion_target(snapshot, edit, original_field)
        if self.writer_target:
            sent = self.write_to_desk(text)
            self.writer_target = None
        elif snapshot.native and (original_field or (edit and target == snapshot.target)):
            sent = replace_native(snapshot.target, snapshot.native, text)
        elif target and ("\n" in text or "\r" in text):
            native = native_field(target)
            sent = bool(native and replace_native(target, native[0], text))
        else:
            sent = type_text(text, target)
        self.set_status("Dictation ready", warning + ("Text sent to the active field." if sent else
                        "Insertion could not be confirmed. Use Paste Again or copy the transcript."))
        self.processing = False

    def paste_again(self):
        if not self.last_text or self.processing or self.recorder is not None:
            return
        self.processing = True
        if self.writer_focused():
            self.writer_target = self.writer_state()
        self.insert(self.last_text, "", Snapshot(), False, False)

    def result(self, data):
        text, warning, snapshot, edit, original_field = data
        if not text:
            self.writer_target = None
            self.set_status("Ready to dictate", "No speech detected.")
            self.processing = False
            return
        self.last_text = text
        self.history.insert(0, text)
        self.history = self.history[:20]
        self.history_list.delete(0, "end")
        for transcript in self.history:
            self.history_list.insert("end", transcript.replace("\n", " ")[:90])
        self.transcript.delete("1.0", "end")
        self.transcript.insert("1.0", text)
        self.insert(text, warning, snapshot, edit, original_field)

    def poll(self):
        if self.instance and self.instance.show_requested():
            self.show()
        while True:
            try:
                event, data = self.messages.get_nowait()
            except queue.Empty:
                break
            if event == "toggle":
                self.toggle(data)
            elif event == "hold":
                self.hold(data)
            elif event == "paste":
                self.paste_again()
            elif event == "hotkey_error":
                self.set_status("Shortcut unavailable", f"The {data} shortcut is in use. Change it in General settings.")
            elif event == "error":
                self.set_status("Dictation failed", data)
                self.processing = False
                self.writer_target = None
            elif event == "result":
                self.result(data)
            elif event == "show":
                self.show()
            elif event == "quit":
                self.close()
                return
        self.check_hold()
        self.root.after(40, self.poll)

    def close(self):
        if not self.discard_writing():
            return
        self.hotkey.close()
        self.tray.stop()
        if self.instance:
            self.instance.close()
        if self.recorder is not None:
            try:
                self.recorder.stop()
            except sd.PortAudioError:
                pass
        self.root.destroy()


if __name__ == "__main__":
    instance = SingleInstance()
    if instance.already_running:
        instance.close()
    else:
        window = tk.Tk()
        Notype(window, instance)
        window.mainloop()

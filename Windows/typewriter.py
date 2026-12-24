"""The local Typewriter letter library and paper editor."""

from dataclasses import asdict
from datetime import datetime
from pathlib import Path
import json
import random
import threading
from array import array
import math
import queue
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from tkinter.font import Font
import winsound

from PIL import Image, ImageColor, ImageDraw, ImageFilter, ImageFont, ImageTk

from letters import (DEFAULT_STYLE, FLOWERS, FORMATS, INKS, LIMIT, MARGINS, PAPERS, STAMPS, SWIFT_EPOCH,
                     Letter, LetterStore, block_text, export_letter, render_letter, resource_path, ribbon_color)
from sketch import render_block
from provider import wav_bytes
import theme
from theme import GREEN, PAGE, SANS, TYPE, mix, px

PAPER = "#fbf8f1"
FINISHES = {"Walnut": "#694a36", "Cherry": "#904e36", "Ebony": "#242422", "Cream enamel": "#e8e2d7",
            "Sea glass": "#8eb9ad", "Brass": "#c6a36b"}
RAILS = {"Chrome": "#a5a8a7", "Gunmetal": "#5e6264", "Brass": "#b39764"}


def typewriter_audio(bell=False):
    rate = 16000
    duration = 0.14 if bell else 0.032
    count = int(duration * rate)
    noise = random.Random(42)
    samples = array("h")
    for index in range(count):
        time = index / rate
        envelope = math.exp(-time * (28 if bell else 130))
        if bell:
            value = (math.sin(2 * math.pi * 1600 * time) + 0.35 * math.sin(2 * math.pi * 2810 * time)) * 2200
        else:
            value = (noise.uniform(-1, 1) + .5 * math.sin(2 * math.pi * 510 * time)) * 3500
        samples.append(int(value * envelope))
    return wav_bytes(samples.tobytes(), rate)


class TypewriterSounds:
    def __init__(self):
        self.queue = queue.Queue(maxsize=2)
        self.clack = typewriter_audio()
        self.bell = typewriter_audio(True)
        threading.Thread(target=self.play, daemon=True).start()

    def emit(self, bell=False):
        try:
            self.queue.put_nowait(self.bell if bell else self.clack)
        except queue.Full:
            pass

    def play(self):
        while True:
            data = self.queue.get()
            try:
                winsound.PlaySound(data, winsound.SND_MEMORY)
            except RuntimeError:
                pass


class TypewriterDesk:
    def __init__(self, parent, error):
        self.parent = parent
        self.error = error
        try:
            self.store = LetterStore()
        except (OSError, ValueError, TypeError, AttributeError):
            self.store = None
        self.current = None
        self.flow = None  # Runs a letter change as a transition.
        self.mini = None
        self.mini_editor = None
        self.mini_revision = 0
        self.mini_note = None
        self.mini_loading = False
        self.mini_dirty = False
        self.sounds = TypewriterSounds()
        self.preferences_path = self.store.path.with_name("studio.json") if self.store else None
        try:
            prefs = json.loads(self.preferences_path.read_text(encoding="utf-8")) if self.preferences_path else {}
        except (OSError, ValueError):
            prefs = {}
        self.preferences = prefs if isinstance(prefs, dict) else {}
        self.loading = False
        self.pending = None
        self.feed = []
        self.feed_timer = None
        self.revision = 0
        self.block_tags = {}
        self.drawings = {}  # Hidden marker character: (block, picture)
        self.stop_sketch = None
        self.trash = tk.BooleanVar(value=False)
        self.query = tk.StringVar()
        self.correction = tk.StringVar(value=self.preferences.get("correction", "Erase"))
        self.lamp = tk.BooleanVar(value=self.preferences.get("lamp", False))
        self.machine_visible = tk.BooleanVar(value=self.preferences.get("machine", True))
        self.capsule = tk.StringVar(value=self.preferences.get("capsule", "Walnut"))
        self.rail = tk.StringVar(value=self.preferences.get("rail", "Chrome"))
        self.sound = tk.BooleanVar(value=self.preferences.get("sound", True))
        self.bell = tk.BooleanVar(value=self.preferences.get("bell", True))
        self.curved = tk.BooleanVar(value=self.preferences.get("curved", True))
        self.warmth = tk.DoubleVar(value=self.preferences.get("warmth", 0.6))
        self.intensity = tk.DoubleVar(value=self.preferences.get("intensity", 0.7))
        self.beam = tk.DoubleVar(value=self.preferences.get("beam", 0.55))
        self.count = tk.StringVar(value="0 / 3000")
        self.style_options = {}

        body = ttk.Frame(parent)
        body.pack(fill="both", expand=True)
        sidebar = ttk.Frame(body, padding=px(0, 0, 18, 0))
        sidebar.pack(side="left", fill="y")
        theme.headline(sidebar, "Your *letters*", 40).pack(anchor="w", pady=px(0, 6))
        theme.search(sidebar, self.query, width=22).pack(fill="x")
        self.query.trace_add("write", lambda *_: self.refresh())
        self.delete_button = theme.button(sidebar, "Delete", self.delete_restore)
        self.delete_button.pack(side="bottom", fill="x")
        trash = ttk.Frame(sidebar)
        trash.pack(side="bottom", fill="x", pady=px(8))
        ttk.Label(trash, text="Recently deleted").pack(side="left")
        theme.Switch(trash, self.trash).pack(side="right")
        self.trash.trace_add("write", lambda *_: self.refresh())
        theme.button(sidebar, "New letter", self.new, "Primary.").pack(side="bottom", fill="x")
        self.list = theme.listbox(sidebar, 6, "No letters to show.", width=25)
        self.list.master.pack(fill="both", expand=True, pady=px(8, 10))
        self.list.bind("<<ListboxSelect>>", self.select)

        desk = ttk.Frame(body)
        desk.pack(side="left", fill="both", expand=True)
        # The toolbar goes in before the paper, which takes whatever height is left.
        toolbar = ttk.Frame(desk)
        toolbar.pack(side="bottom", fill="x", pady=px(12, 0))
        ttk.Label(toolbar, textvariable=self.count, style="Hint.TLabel").pack(side="right")
        for title, command in (("Style", self.style_dialog), ("Share / export", self.export_menu),
                               ("First line", self.first_line), ("Mini", self.open_mini)):
            theme.button(toolbar, title, command).pack(side="left", padx=px(0, 6))
        self.paper = tk.Frame(desk, background=PAPER, highlightthickness=1, highlightbackground=theme.EDGE,
                              highlightcolor=theme.EDGE)
        self.paper.pack(fill="both", expand=True)
        self.machine = tk.Canvas(self.paper, height=px(68), background=PAPER, highlightthickness=0)
        self.machine.pack(fill="x")
        self.machine.bind("<Configure>", self.draw_machine)
        self.machine_key = self.carriage = None
        self.carriage_x = self.carriage_goal = 0
        self.stop_carriage = None
        self.editor = tk.Text(self.paper, wrap="word", undo=True, font=(TYPE, 14), background=PAPER, width=20, height=4,
                              foreground=INKS["black"], insertbackground=GREEN, padx=px(30), pady=px(14),
                              selectbackground=GREEN, selectforeground=theme.FIELD,
                              relief="flat", borderwidth=0, highlightthickness=0, spacing1=px(3), spacing3=px(4))
        self.editor.pack(fill="both", expand=True)
        self.hint = tk.Label(self.paper, text="Start typing, or use your shortcut and speak.", font=(TYPE, 13),
                             foreground="#7a7263", background=PAPER, cursor="xterm", justify="left")
        self.hint.bind("<Button-1>", lambda _event: self.editor.focus_set())
        self.editor.bind("<Configure>", self.resized)
        self.editor.tag_configure("struck", overstrike=True)
        self.editor.tag_configure("marker", elide=True)
        self.editor.bind("<<Copy>>", lambda _event: self.copy_selection())
        self.editor.bind("<<Cut>>", lambda _event: self.copy_selection(True))
        self.editor.bind("<<Modified>>", self.modified)
        self.editor.bind("<BackSpace>", self.backspace)
        self.editor.bind("<KeyPress>", lambda _event: self.finish_feed())
        self.editor.bind("<Button-1>", lambda _event: self.finish_feed())
        self.editor.bind("<ButtonRelease-1>", self.draw_machine, add="+")
        self.editor.bind("<KeyRelease>", self.key_release)
        self.editor.edit_modified(False)
        self.refresh()
        if self.store and self.store.notes:
            active = next((note for note in self.store.notes if note.deletedAt is None), None)
            if active:
                self.open(active)
        if self.store is None:
            self.error("The existing Typewriter library could not be read. Export any new writing manually.")
        elif self.preferences.get("showWidget", False):
            self.parent.after(250, self.open_mini)

    def save_preferences(self):
        if not self.preferences_path:
            return
        self.preferences.update(correction=self.correction.get(), lamp=self.lamp.get(), machine=self.machine_visible.get(),
                                capsule=self.capsule.get(), rail=self.rail.get(), sound=self.sound.get(), bell=self.bell.get(),
                                curved=self.curved.get(), warmth=self.warmth.get(), intensity=self.intensity.get(),
                                beam=self.beam.get())
        try:
            self.preferences_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.preferences_path.with_suffix(".tmp")
            temporary.write_text(json.dumps(self.preferences), encoding="utf-8")
            temporary.replace(self.preferences_path)
        except OSError:
            self.error("Could not save Typewriter studio preferences.")

    def key_release(self, event):
        self.draw_machine()
        if self.sound.get() and (self.current is None or self.current.soundOn):
            if event.keysym == "Return" and self.bell.get():
                self.sounds.emit(True)
            elif event.char and event.char.isprintable():
                self.sounds.emit()

    def focused_editor(self):
        for editor in (self.editor, self.mini_editor):
            if editor is not None and editor.winfo_exists() and editor.focus_displayof() == editor:
                return editor
        return None

    @staticmethod
    def mini_is_plain(note):
        return (note is not None and note.deletedAt is None and not note.blocks
                and not any(glyph.get("struck") for glyph in note.glyphs))

    @staticmethod
    def trim_to_limit(text, limit=LIMIT):
        count = 0
        for index, character in enumerate(text):
            if character != "\n":
                if count >= limit:
                    return text[:index]
                count += 1
        return text

    def sync_mini(self):
        if not self.mini_editor or not self.mini_note:
            return
        if self.store and self.mini_note not in self.store.notes:
            self.close_mini(preserve=True, flush=False)
            return
        editable = self.mini_is_plain(self.mini_note)
        expected = self.mini_note.text
        self.mini_loading = True
        try:
            self.mini_editor.configure(state="normal")
            if self.mini_editor.get("1.0", "end-1c") != expected:
                cursor = self.mini_editor.index("insert")
                self.mini_editor.delete("1.0", "end")
                self.mini_editor.insert("1.0", expected)
                try:
                    self.mini_editor.mark_set("insert", cursor)
                except tk.TclError:
                    self.mini_editor.mark_set("insert", "end-1c")
            self.mini_editor.edit_modified(False)
            self.mini_dirty = False
            self.mini_editor.configure(state="normal" if editable else "disabled")
        finally:
            self.mini_loading = False

    def open_mini(self):
        if self.mini is not None:
            self.mini.lift()
            self.mini_editor.focus_set()
            return
        if not self.store:
            return
        try:
            identifier = self.preferences.get("quickID")
            self.mini_note = next((note for note in self.store.notes if note.id == identifier and note.deletedAt is None), None)
            if not self.mini_note:
                self.mini_note = self.store.new()
                self.mini_note.flower = "yellow"
                self.store.update(self.mini_note)
                self.preferences["quickID"] = self.mini_note.id
                self.save_preferences()
            self.mini = tk.Toplevel(self.parent)
            self.mini.title("Notype — Mini typewriter")
            self.mini.geometry("{}x{}".format(*px(400, 260)))
            self.mini.attributes("-topmost", True)
            self.mini.configure(background=PAPER)
            self.mini.protocol("WM_DELETE_WINDOW", self.close_mini)
            ttk.Label(self.mini, text="notype  ·  quick letter", font=(TYPE, 12), foreground=theme.SOFT, background=PAPER).pack(pady=px(11, 2))
            self.mini_editor = tk.Text(self.mini, font=("Special Elite", 13), wrap="word", undo=True,
                                       background=PAPER, foreground=INKS["black"], padx=px(16), pady=px(10), relief="flat",
                                       insertbackground=GREEN, highlightthickness=0)
            self.mini_editor.pack(fill="both", expand=True, padx=px(8), pady=px(0, 8))
            self.mini_editor.bind("<<Modified>>", self.mini_modified)
            self.sync_mini()
            self.mini_editor.focus_set()
            self.preferences["showWidget"] = True
            self.save_preferences()
            self.refresh()
        except OSError:
            self.error("Could not open the quick letter.")

    def mini_modified(self, _event):
        if self.mini_loading or not self.mini_editor or not self.mini_editor.edit_modified():
            return
        self.mini_editor.edit_modified(False)
        self.mini_dirty = True
        self.mini_revision += 1
        self.flush_mini()

    def flush_mini(self):
        if (self.mini_loading or not self.mini_dirty or not self.mini_editor
                or not self.mini_note or not self.mini_is_plain(self.mini_note)):
            return
        raw_text = self.mini_editor.get("1.0", "end-1c")
        text = self.trim_to_limit(raw_text, LIMIT)
        if len(text) < len(raw_text):
            self.mini_loading = True
            try:
                self.mini_editor.delete(f"1.0 + {len(text)} chars", "end-1c")
                self.mini_editor.edit_modified(False)
            finally:
                self.mini_loading = False
        self.mini_dirty = False
        if self.mini_note.text != text:
            self.mini_note.glyphs = [{"text": character, "struck": False, "jitter": 0} for character in text]
            self.mini_note.blocks = []
            if self.store:
                self.store.update(self.mini_note)
            if self.current is self.mini_note:
                self.open(self.current)
            self.refresh()

    def close_mini(self, preserve=False, flush=True):
        if flush:
            self.flush_mini()
        if self.mini:
            self.mini.destroy()
        self.mini = self.mini_editor = self.mini_note = None
        self.mini_loading = self.mini_dirty = False
        if not preserve:
            self.preferences["showWidget"] = False
            self.save_preferences()

    def close(self):
        self.flush()
        self.close_mini(preserve=True)
        self.save_preferences()

    def refresh(self):
        query = self.query.get().casefold()
        notes = self.store.notes if self.store else ([self.current] if self.current else [])
        self.filtered = [note for note in notes if (note.deletedAt is not None) == self.trash.get()
                         and query in note.text.casefold()]
        self.list.delete(0, "end")
        self.rows = []
        month = None
        for note in self.filtered:
            date = datetime.fromtimestamp((note.deletedAt if self.trash.get() else note.updatedAt) + SWIFT_EPOCH)
            group = date.strftime("%B %Y")
            if group != month:
                self.list.insert("end", group.upper())
                self.list.itemconfigure("end", foreground=theme.SOFT, selectbackground=theme.FIELD, selectforeground=theme.SOFT)
                self.rows.append(None)
                month = group
            flower = "✳ " if note.flower != "none" else "  "
            self.list.insert("end", flower + note.title)
            self.rows.append(note)
            if note.flower != "none":
                self.list.itemconfigure("end", foreground=note.flower if note.flower != "yellow" else "#ad861c")
        if self.current is not None and self.current in self.rows:
            self.list.selection_set(self.rows.index(self.current))
        self.delete_button.configure(text="Restore or delete…" if self.trash.get() else "Delete")

    def select(self, _event):
        selected = self.list.curselection()
        if selected:
            note = self.rows[selected[0]]
            if note is None:
                return
            if note is not self.current:
                self.flush()
                self.turn(note)

    def turn(self, note):
        """Open a letter as a fresh sheet sliding in."""
        if self.flow:
            self.flow.run(self.editor.master, lambda: self.open(note))
        else:
            self.open(note)

    def open(self, note):
        self.finish_feed()
        self.loading = True
        self.current = note
        self.revision += 1
        self.editor.configure(state="normal")
        self.editor.delete("1.0", "end")
        self.block_tags.clear()
        self.drawings.clear()
        blocks = {block["id"]: block for block in note.blocks}
        for glyph in note.glyphs:
            if glyph.get("block") in blocks:
                self.add_block(blocks[glyph["block"]], "end-1c")
            else:
                self.editor.insert("end-1c", glyph.get("text", ""), ("struck",) if glyph.get("struck") else ())
        self.editor.edit_reset()
        self.editor.edit_modified(False)
        self.editor.mark_set("insert", "end-1c")
        self.editor.configure(state="disabled" if note.deletedAt is not None else "normal")
        self.loading = False
        self.apply_style()
        self.refresh()

    def new(self):
        self.flush()
        try:
            note = self.store.new(self.preferences.get("defaultStyle")) if self.store else Letter()
            self.trash.set(False)
            self.turn(note)
            self.editor.focus_set()
        except OSError:
            self.error("Could not create a local letter.")

    def delete_restore(self):
        if not self.current or not self.store:
            return
        self.flush()
        try:
            if self.current.deletedAt is not None:
                if messagebox.askyesno("Notype", "Restore this letter to your library?"):
                    self.store.restore(self.current)
                    self.trash.set(False)
                    self.open(self.current)
                elif messagebox.askyesno("Notype", "Permanently delete this letter?"):
                    self.store.purge(self.current)
                    self.current = None
            elif messagebox.askyesno("Notype", "Move this letter to Recently Deleted?"):
                self.store.delete(self.current)
                self.current = None
            if self.current is None:
                active = next((note for note in self.store.notes if note.deletedAt is None), None)
                if active:
                    self.open(active)
                else:
                    self.loading = True
                    self.editor.configure(state="normal")
                    self.editor.delete("1.0", "end")
                    self.editor.edit_modified(False)
                    self.loading = False
            self.refresh()
            self.sync_mini()
        except OSError:
            self.error("Could not update the library.")

    def modified(self, _event):
        if self.loading or not self.editor.edit_modified():
            return
        self.match_pictures()
        self.editor.edit_modified(False)
        self.revision += 1
        self.update_hint()
        if self.pending:
            self.parent.after_cancel(self.pending)
        self.pending = self.parent.after(300, self.flush)

    def resized(self, event):
        self.hint.configure(wraplength=max(1, event.width - px(80)))
        if self.drawings and event.width != self.drawn_width:
            self.draw_blocks()

    def picture(self, block, progress=1):
        self.drawn_width = self.editor.winfo_width()
        width = max(px(160), self.drawn_width - 2 * int(self.editor.cget("padx")) - px(4))
        size = max(8, round(Font(font=self.editor.cget("font")).metrics("ascent") * 1.1))
        font = ImageFont.truetype(str(resource_path("Fonts/SpecialElite-Regular.ttf")), size)
        return render_block(block, width, font, self.editor.cget("background"), self.editor.cget("foreground"), progress)

    def draw_blocks(self):
        """Redraw every table and diagram to match the paper, ink and width."""
        if self.stop_sketch:
            self.stop_sketch()
        for marker, (block, _old) in list(self.drawings.items()):
            photo = ImageTk.PhotoImage(self.picture(block), master=self.editor)
            if self.shown_as(marker) in self.pictures():
                self.editor.image_configure(self.shown_as(marker), image=photo)
            self.drawings[marker] = block, photo

    def shown_as(self, marker):
        return f"drawing{ord(marker)}"

    def pictures(self):
        return {name for _kind, name, _index in self.editor.dump("1.0", "end", image=True)}

    def match_pictures(self):
        """Keep each picture and its hidden marker together through deleting, cutting and undo."""
        pictures = self.pictures() if self.drawings else ()
        for marker, (_block, photo) in self.drawings.items():
            name = self.shown_as(marker)
            position = self.editor.search(marker, "1.0", "end", elide=True)
            if position and name not in pictures:
                if "marker" in self.editor.tag_names(position):  # The picture was deleted.
                    self.editor.delete(position)
                else:  # Undo brought the marker back.
                    self.editor.tag_add("marker", position)
                    self.editor.image_create(position, image=photo, name=name, align="center")
            elif name in pictures and not position:
                self.editor.delete(name)

    def written(self, start, end, editor=None):
        """Text from an editor, with each table and diagram in words."""
        text = (editor or self.editor).get(start, end)
        for marker, (block, _photo) in self.drawings.items():
            text = text.replace(marker, block_text(block))
        return text

    def copy_selection(self, cut=False):
        if self.editor.tag_ranges("sel"):
            self.editor.clipboard_clear()
            self.editor.clipboard_append(self.written("sel.first", "sel.last"))
            if cut and self.editor.cget("state") == "normal":
                self.editor.delete("sel.first", "sel.last")
        return "break"

    def add_drawing(self, block, position, sketch):
        marker = chr(0xE000 + len(self.drawings))
        photo = ImageTk.PhotoImage(self.picture(block, 0 if sketch else 1), master=self.editor)
        self.drawings[marker] = block, photo
        position = self.editor.index(position)
        self.editor.insert(position, marker, ("marker",))
        self.editor.image_create(position, image=photo, name=self.shown_as(marker), align="center")
        if sketch:
            seconds = 1.6 if block["kind"] == "diagram" else .3 + .14 * (len(block["rows"]) + 1)
            self.stop_sketch = theme.animate(self.editor, seconds * 1000, lambda progress: photo.paste(self.picture(block, progress)))
            return round(seconds * 1000)
        return 0

    def add_block(self, block, position, sketch=False):
        """Returns how long the block takes to draw itself, in milliseconds."""
        if block["kind"] != "title":
            return self.add_drawing(block, position, sketch)
        identifier = "block_" + block["id"]
        self.block_tags[identifier] = block
        self.editor.tag_configure(identifier, font=(TYPE, 18), justify="center", underline=True, spacing1=px(8), spacing3=px(10))
        self.editor.insert(position, block_text(block), (identifier,))
        return 0

    def insert_composition(self, pieces, start, end, editor=None):
        if editor is self.mini_editor and editor is not None:
            if str(editor.cget("state")) == "disabled":
                return False
            editor.delete(start, end)
            editor.insert(start, "\n\n".join(block_text(piece) for piece in pieces))
            self.mini_dirty = True
            self.flush_mini()
            return True
        if self.editor.cget("state") == "disabled":
            return False
        self.finish_feed()
        self.editor.edit_separator()
        self.editor.delete(start, end)
        self.editor.mark_set("insert", start)
        for index, piece in enumerate(pieces):
            if index:
                self.feed.append(("text", "\n\n"))
            if piece["kind"] == "text":
                text = piece["text"]
                self.feed.extend(("text", text[offset:offset + 4]) for offset in range(0, len(text), 4))
            else:
                self.feed.append(("block", piece))
        self.feed_next()
        return True

    def apply_feed(self, action, sketch=False):
        kind, data = action
        if kind == "text":
            self.editor.insert("insert", data)
            return 0
        return self.add_block(data, "insert", sketch)

    def feed_next(self):
        self.feed_timer = None
        if not self.feed:
            self.editor.edit_separator()
            self.flush()
            return
        wait = self.apply_feed(self.feed.pop(0), True)
        self.editor.see("insert")
        self.draw_machine()
        if self.sound.get() and (self.current is None or self.current.soundOn):
            self.sounds.emit()
        self.feed_timer = self.parent.after(max(24, wait), self.feed_next)

    def finish_feed(self):
        if self.feed_timer is not None:
            self.parent.after_cancel(self.feed_timer)
            self.feed_timer = None
            if self.stop_sketch and self.drawings:
                self.draw_blocks()  # Finish a half-drawn sketch.
        if self.feed:
            for action in self.feed:
                self.apply_feed(action)
            self.feed.clear()
            self.editor.edit_separator()

    def editor_glyphs(self):
        text = self.editor.get("1.0", "end-1c")
        blocks = {}
        strikes = set()
        for tag in self.editor.tag_names():
            if tag != "struck" and tag not in self.block_tags:
                continue
            ranges = self.editor.tag_ranges(tag)
            for start, end in zip(ranges[::2], ranges[1::2]):
                begin = len(self.editor.get("1.0", start))
                finish = begin + len(self.editor.get(start, end))
                if tag == "struck":
                    strikes.update(range(begin, finish))
                elif text[begin:finish] == block_text(self.block_tags[tag]):
                    blocks[begin] = (finish, self.block_tags[tag])
        glyphs, attached = [], []
        position, count = 0, 0
        while position < len(text):
            if text[position] != "\n" and count >= LIMIT:
                break
            if text[position] in self.drawings:
                block = self.drawings[text[position]][0]
                glyphs.append({"text": "\ufffc", "struck": False, "jitter": 0, "block": block["id"]})
                attached.append(block)
                count += 1
                position += 1
                continue
            if position in blocks:
                finish, block = blocks[position]
                glyphs.append({"text": "\ufffc", "struck": False, "jitter": 0, "block": block["id"]})
                attached.append(block)
                count += 1
                position = finish
                continue
            character = text[position]
            prior = self.current.glyphs[len(glyphs)] if self.current and len(glyphs) < len(self.current.glyphs) else {}
            jitter = prior.get("jitter", 0) if prior.get("text") == character else random.choice((-1, 0, 1))
            glyphs.append({"text": character, "struck": position in strikes, "jitter": 0 if character == "\n" else jitter})
            count += character != "\n"
            position += 1
        return glyphs, attached, position, count

    def flush(self):
        self.finish_feed()
        if self.pending:
            self.parent.after_cancel(self.pending)
            self.pending = None
        if self.loading or self.editor.cget("state") == "disabled":
            return
        glyphs, blocks, position, count = self.editor_glyphs()
        if self.current is None and not glyphs:
            return
        try:
            if self.current is None:
                self.current = self.store.new() if self.store else Letter()
            if position < len(self.editor.get("1.0", "end-1c")):
                self.loading = True
                self.editor.delete(f"1.0 + {position} chars", "end-1c")
                self.editor.edit_modified(False)
                self.loading = False
            changed = glyphs != self.current.glyphs or blocks != self.current.blocks
            self.current.glyphs, self.current.blocks = glyphs, blocks
            self.count.set(f"{count} / {LIMIT}")
            if changed and self.store:
                self.store.update(self.current)
            if self.current is self.mini_note:
                self.sync_mini()
            self.refresh()
        except OSError:
            self.error("Could not autosave the letter. Export a copy before closing.")

    def backspace(self, _event):
        self.finish_feed()
        if self.correction.get() != "Strike through" or self.editor.tag_ranges("sel"):
            return None
        if self.editor.compare("insert", "==", "1.0"):
            return "break"
        position = self.editor.index("insert -1c")
        while self.editor.compare(position, ">=", "1.0"):
            char = self.editor.get(position, f"{position}+1c")
            if not char:
                return "break"
            if char in self.drawings:
                self.editor.delete(position)
                return "break"
            if "struck" not in self.editor.tag_names(position):
                if char in (" ", "\n"):
                    self.editor.delete(position, f"{position}+1c")
                else:
                    self.editor.tag_add("struck", position, f"{position}+1c")
                    self.editor.edit_modified(True)
                return "break"
            if position == "1.0":
                break
            position = self.editor.index(f"{position}-1c")
        return "break"

    def apply_style(self):
        style = self.current.style if self.current else DEFAULT_STYLE
        paper = PAPERS.get(style["paper"], PAPER)
        ink = ribbon_color(style)
        if self.lamp.get():
            base = ImageColor.getrgb(paper)
            warmth = self.warmth.get()
            intensity = self.intensity.get() * .22
            light = (255, int(254 - 55 * warmth), int(245 - 105 * warmth))
            paper = "#" + "".join(f"{int(a * (1 - intensity) + b * intensity):02x}" for a, b in zip(base, light))
        self.editor.configure(background=paper, foreground=ink, font=(TYPE, int(12 * style["scale"] / 100)),
                              padx=px(180 * MARGINS.get(style["margin"], 0.16)))
        self.paper.configure(background=paper)
        self.hint.configure(background=paper, foreground=mix(paper, ink, .55), font=(TYPE, int(12 * style["scale"] / 100)))
        self.draw_blocks()
        self.draw_machine()
        self.count.set(f"{self.current.character_count if self.current else 0} / {LIMIT}")

    def update_hint(self):
        if self.editor.get("1.0", "1.1").strip("\n") or self.editor.compare("end-1c", "!=", "1.0"):
            self.hint.place_forget()
        else:
            self.hint.place(in_=self.editor, bordermode="outside", x=int(self.editor.cget("padx")) + px(4),
                            y=int(str(self.editor.cget("pady"))) + px(2))

    def draw_machine(self, _event=None):
        """Render the rail only when its look or size changes; otherwise just move the carriage."""
        self.update_hint()
        canvas = self.machine
        paper = self.editor.cget("background")
        width = max(px(200), canvas.winfo_width())
        key = (width, paper, self.machine_visible.get(), self.capsule.get(), self.rail.get(), self.curved.get(),
               self.lamp.get(), self.warmth.get(), self.intensity.get(), self.beam.get())
        if key != self.machine_key:
            self.machine_key = key
            canvas.delete("all")
            canvas.configure(background=paper, height=px(68) if self.machine_visible.get() else px(4))
            self.carriage = None
            if self.machine_visible.get():
                self.rail_photo = ImageTk.PhotoImage(self.rail_image(width, paper), master=canvas)
                canvas.create_image(0, 0, image=self.rail_photo, anchor="nw")
                self.capsule_photo = ImageTk.PhotoImage(self.capsule_image(), master=canvas)
                self.carriage = canvas.create_image(self.carriage_x, px(32), image=self.capsule_photo)
        if self.carriage is None:
            return
        caret = self.editor.bbox("insert")
        margin = px(56)
        goal = min(width - margin, max(margin, caret[0] if caret else margin))
        if goal == self.carriage_goal and _event is None and self.stop_carriage:
            return
        if self.stop_carriage:
            self.stop_carriage()
        self.carriage_goal, start = goal, self.carriage_x or goal

        def step(progress):
            self.carriage_x = start + (goal - start) * progress
            if self.carriage is not None:
                canvas.coords(self.carriage, round(self.carriage_x), px(32))
        # A carriage return travels further, so it takes a little longer than a keystroke.
        self.stop_carriage = theme.animate(canvas, 90 + min(200, abs(goal - start) / theme.scale / 2), step)

    def rail_image(self, width, paper):
        height, middle = px(68), px(32)
        image = Image.new("RGB", (width, height), paper)
        if self.lamp.get():
            glow = Image.new("L", (width, height))
            beam = width * (.25 + .6 * self.beam.get()) / 2
            ImageDraw.Draw(glow).ellipse((width / 2 - beam, -height, width / 2 + beam, height * .8),
                                         fill=int(60 + 130 * self.intensity.get()))
            glow = glow.filter(ImageFilter.GaussianBlur(px(16)))
            image.paste(mix("#fff3d8", "#e9b872", self.warmth.get()), mask=glow)
        draw = ImageDraw.Draw(image)
        if self.curved.get():
            # The sheet rolls out from under the bar, so it darkens towards it.
            shade = Image.new("L", (1, height))
            for y in range(height):
                shade.putpixel((0, y), max(0, int(58 * (1 - abs(y - middle) / px(30)))))
            image.paste("#4b4335", mask=shade.resize((width, height)))
        half = px(6)
        metal = RAILS.get(self.rail.get(), "#a5a8a7")
        for y in range(-half, half + 1):
            place = (y + half) / (2 * half)
            tone = mix(metal, "#ffffff", .75 * (1 - abs(place - .28) / .28)) if place < .56 else mix(metal, "#1d1b18", (place - .56) * 1.3)
            draw.line((0, middle + y, width, middle + y), fill=tone)
        draw.line((0, middle - half - 1, width, middle - half - 1), fill="#6f6a60")
        draw.line((0, middle + half + 1, width, middle + half + 1), fill="#3a362f")
        return image

    def capsule_image(self):
        zoom, (width, height) = 4, px(84, 34)
        pad = px(6)
        size = ((width + 2 * pad) * zoom, (height + 2 * pad) * zoom)
        finish = FINISHES.get(self.capsule.get(), "#694a36")
        shape = Image.new("L", size)
        frame = (pad * zoom, pad * zoom, (pad + width) * zoom, (pad + height) * zoom)
        ImageDraw.Draw(shape).rounded_rectangle(frame, height * zoom // 2, fill=255)
        column = Image.new("RGB", (1, size[1]))
        for y in range(size[1]):
            place = min(1, max(0, (y / zoom - pad) / height))
            column.putpixel((0, y), ImageColor.getrgb(mix(mix(finish, "#ffffff", .30), mix(finish, "#000000", .38), place)))
        image = Image.new("RGBA", size)
        shadow = shape.filter(ImageFilter.GaussianBlur(px(2) * zoom))
        image.paste((30, 24, 16, 255), (0, px(2) * zoom), shadow.point(lambda value: value * 2 // 5))
        body = column.resize(size).convert("RGBA")
        body.putalpha(shape)
        image.alpha_composite(body)
        light = sum(ImageColor.getrgb(finish)) > 480
        draw = ImageDraw.Draw(image)
        try:
            font = ImageFont.truetype(str(resource_path("Fonts/SpecialElite-Regular.ttf")), px(14) * zoom)
        except OSError:
            font = ImageFont.load_default()
        draw.text((size[0] // 2 - px(3) * zoom, size[1] // 2 + px(1) * zoom), "notype", font=font, anchor="mm",
                  fill="#3a2f24" if light else "#f4efe5")
        x, y, dot = (pad + width - px(13)) * zoom, size[1] // 2, px(2) * zoom
        draw.ellipse((x - dot, y - dot, x + dot, y + dot), fill="#4fc79e")
        return image.resize((width + 2 * pad, height + 2 * pad), Image.Resampling.LANCZOS)

    def style_dialog(self):
        if self.current is None:
            self.new()
        if self.current is None:
            return
        dialog = tk.Toplevel(self.parent)
        dialog.title("Letter settings")
        dialog.transient(self.parent.winfo_toplevel())
        dialog.configure(background=theme.PAGE)
        dialog.resizable(False, False)
        frame = ttk.Frame(dialog, padding=px(22, 14, 22, 18))
        frame.pack(fill="both", expand=True)
        left, right = ttk.Frame(frame), ttk.Frame(frame)
        for column in (0, 1):
            frame.columnconfigure(column, minsize=px(310))
        left.grid(row=0, column=0, sticky="new", padx=px(0, 18))
        right.grid(row=0, column=1, sticky="new")
        variables = {}
        options = {"paper": tuple(PAPERS), "ink": tuple(INKS), "ribbon": ("fresh", "seasoned", "worn", "clean"),
                   "scale": (100, 125, 150), "margin": tuple(MARGINS), "format": tuple(FORMATS),
                   "flower": FLOWERS, "stamp": STAMPS}

        def choice(card, label, variable, values):
            card.row(label).add(theme.combobox(card, variable, values, state="readonly", width=16))
        margin_rule = tk.BooleanVar(value=self.current.style["printedMargin"])
        use_default = tk.BooleanVar(value=False)
        sound_on = tk.BooleanVar(value=self.current.soundOn)
        card = theme.section(left, "This letter")
        for name, values in options.items():
            default = getattr(self.current, name) if name in ("format", "flower", "stamp") else self.current.style[name]
            variables[name] = tk.StringVar(value=default)
            choice(card, name.title(), variables[name], values)
        card.switch("Printed margin", margin_rule)
        card.switch("Sound on this letter", sound_on)
        card.switch("Use this style for new letters", use_default)
        card = theme.section(right, "Typewriter")
        for label, variable, values in (("Correction", self.correction, ("Erase", "Strike through")),
                                        ("Capsule", self.capsule, tuple(FINISHES)), ("Rail", self.rail, tuple(RAILS))):
            choice(card, label, variable, values)
        for label, variable in (("Show typewriter machine", self.machine_visible), ("Curved paper", self.curved),
                                ("Typewriter sounds", self.sound), ("Carriage bell", self.bell)):
            card.switch(label, variable)
        card = theme.section(right, "Desk lamp")
        card.switch("Lamp on", self.lamp)
        for label, variable in (("Warmth", self.warmth), ("Intensity", self.intensity), ("Beam", self.beam)):
            card.row(label).add(ttk.Scale(card, from_=0, to=1, variable=variable, style="Horizontal.TScale", length=px(150)))

        def apply():
            for name, variable in variables.items():
                value = int(variable.get()) if name == "scale" else variable.get()
                if name in ("format", "flower", "stamp"):
                    setattr(self.current, name, value)
                else:
                    self.current.style[name] = value
            self.current.style["printedMargin"] = margin_rule.get()
            self.current.soundOn = sound_on.get()
            if use_default.get():
                self.preferences["defaultStyle"] = self.current.style.copy()
            if self.store:
                self.store.update(self.current)
            self.apply_style()
            self.save_preferences()
            self.refresh()
            dialog.destroy()
        theme.button(frame, "Apply", apply, "Primary.").grid(row=1, column=1, sticky="e")

    def first_line(self):
        lines = ("Dear future me,", "It started with a sound.", "Here is what I know so far:",
                 "Things I want to remember about today:", "Hello from my desk.", "Before I forget,")
        if self.editor.cget("state") == "normal":
            self.editor.insert("insert", random.choice(lines) + "\n\n")
            self.editor.focus_set()

    def export_menu(self):
        self.flush()
        menu = tk.Menu(self.parent, tearoff=False)
        menu.add_command(label="Copy letter", command=self.copy)
        menu.add_command(label="Preview letter", command=self.preview)
        menu.add_command(label="Export plain text…", command=lambda: self.export(".txt"))
        menu.add_command(label="Export PDF…", command=lambda: self.export(".pdf"))
        menu.add_command(label="Export image…", command=lambda: self.export(".png"))
        menu.add_command(label="Export story image…", command=lambda: self.export(".png", True))
        menu.add_separator()
        menu.add_command(label="Back up all letters…", command=self.backup)
        menu.add_command(label="Import letters or text…", command=self.import_file)
        menu.tk_popup(self.parent.winfo_pointerx(), self.parent.winfo_pointery())

    def preview(self):
        if not self.current:
            return
        try:
            image = render_letter(self.current)[0]
            image.thumbnail((540, 760))
            window = tk.Toplevel(self.parent)
            window.title(self.current.title)
            photo = ImageTk.PhotoImage(image)
            label = tk.Label(window, image=photo, background=PAPER)
            label.image = photo
            label.pack()
        except (OSError, ValueError):
            self.error("Could not render this letter.")

    def copy(self):
        if self.current:
            self.parent.clipboard_clear()
            self.parent.clipboard_append(self.current.text)

    def export(self, suffix, story=False):
        if not self.current:
            return
        path = filedialog.asksaveasfilename(defaultextension=suffix, initialfile="Letter" + suffix)
        if path:
            try:
                if suffix == ".txt":
                    Path(path).write_text(self.current.text, encoding="utf-8")
                else:
                    export_letter(self.current, path, story)
            except (OSError, ValueError):
                self.error("Could not export the letter.")

    def backup(self):
        if not self.store:
            return
        path = filedialog.asksaveasfilename(defaultextension=".json", initialfile="Notype-Letters.json")
        if path:
            try:
                Path(path).write_text(json.dumps([asdict(note) for note in self.store.notes], ensure_ascii=False), encoding="utf-8")
            except OSError:
                self.error("Could not back up the library.")

    def import_file(self):
        path = filedialog.askopenfilename(filetypes=[("Notype letters and text", "*.json *.txt"), ("All files", "*.*")])
        if not path:
            return
        try:
            if Path(path).suffix.lower() == ".json" and self.store:
                incoming = [Letter.from_data(item) for item in json.loads(Path(path).read_text(encoding="utf-8"))]
                known = {note.id: note for note in self.store.notes}
                for note in incoming:
                    if note.id not in known or known[note.id].updatedAt < note.updatedAt:
                        known[note.id] = note
                self.store.notes = sorted(known.values(), key=lambda note: note.updatedAt, reverse=True)
                self.store.save()
                self.refresh()
            else:
                self.new()
                self.editor.insert("1.0", Path(path).read_text(encoding="utf-8"))
                self.flush()
        except (OSError, ValueError, TypeError, AttributeError):
            self.error("Could not import the selected file.")

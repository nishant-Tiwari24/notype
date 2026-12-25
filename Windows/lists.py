"""A searchable list of entries with add, edit, delete and import, and the window that shows what a rewrite changed."""

import csv
from difflib import SequenceMatcher
import io
import re
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import theme
from theme import SANS, px

IMPORT_BYTES, IMPORT_ROWS = 2_000_000, 5000
HEADINGS = {"heard", "word", "words", "term", "vocabulary", "trigger", "snippet", "phrase", "text", "replacement", "from", "to", "correct",
            "command", "shortcut", "expansion", "content"}


def decode(data):
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def parse_import(text, needs_both):
    """Read (first, second) entries from CSV, or from lines such as "heard => Correct". Returns them and how many lines made no sense."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    first_line = text.lstrip().split("\n", 1)[0]
    if "=>" in text:
        found = [line.split("=>", 1) for line in text.split("\n") if line.strip()]
    else:
        delimiter = max(("\t", ";", ","), key=first_line.count)
        found = [row for row in csv.reader(io.StringIO(text), delimiter=delimiter) if any(cell.strip() for cell in row)]
        if found and all(cell.strip().casefold() in HEADINGS for cell in found[0] if cell.strip()) and len(found) > 1:
            found = found[1:]
    rows, bad = [], 0
    for cells in found:
        cells = [cell.strip() for cell in cells]
        filled = [cell for cell in cells if cell]
        if len(cells) > 1 and cells[0] and cells[1]:
            rows.append((cells[0], cells[1]))
        elif len(filled) == 1 and not needs_both:
            rows.append(("", filled[0]))
        else:
            bad += 1
    return rows, bad


def dialog(parent, title):
    window = tk.Toplevel(parent)
    window.title(title)
    window.transient(parent.winfo_toplevel())
    window.configure(background=theme.PAGE)
    window.resizable(False, False)
    frame = ttk.Frame(window, padding=px(24, 20))
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text=title, style="Heading.TLabel").pack(anchor="w", pady=px(0, 10))
    window.bind("<Escape>", lambda _event: window.destroy())
    return window, frame


class EntryList:
    """fields are (label, kind) with kind "line", "text" or "shortcut". save(rows) stores them or raises ValueError."""

    def __init__(self, page, noun, fields, rows, save, height=6, importing=None, record=None):
        self.page, self.noun, self.fields, self.rows, self.store, self.record = page, noun, fields, list(rows), save, record
        self.query = tk.StringVar()
        self.query.trace_add("write", lambda *_: self.show())
        theme.search(page, self.query).pack(fill="x", pady=px(0, 8))
        self.items = theme.listbox(page, height, f"No {noun}s to show.")
        self.items.master.pack(fill="x", pady=px(0, 8))
        self.items.bind("<Double-Button-1>", lambda _event: self.edit())
        self.items.bind("<Return>", lambda _event: self.edit())
        self.items.bind("<Delete>", lambda _event: self.delete())
        buttons = ttk.Frame(page)
        buttons.pack(fill="x", pady=px(0, 18))
        for text, command in (("Add…", self.add), ("Edit…", self.edit), ("Delete", self.delete)):
            theme.button(buttons, text, command).pack(side="left", padx=px(0, 8))
        if importing is not None:
            self.needs_both = importing == "both"
            theme.button(buttons, "Import…", self.import_file).pack(side="right")
        self.show()

    @staticmethod
    def describe(row):
        first, second = (" ".join(cell.split()) for cell in row[:2])
        return (f"{first}  →  {second}" if first else second)[:160] + (f"   ({row[2]})" if len(row) > 2 and row[2] else "")

    def show(self, rows=None):
        if rows is not None:
            self.rows = list(rows)
        wanted = self.query.get().casefold().strip()
        self.visible = [index for index, row in enumerate(self.rows) if wanted in "\n".join(row).casefold()]
        self.items.delete(0, "end")
        self.items.insert("end", *[self.describe(self.rows[index]) for index in self.visible])

    def save(self, rows):
        self.store(rows)
        self.show(rows)

    def chosen(self):
        selected = self.items.curselection()
        return self.visible[selected[0]] if selected else None

    def delete(self):
        index = self.chosen()
        if index is not None and messagebox.askyesno("Notype", f"Delete “{self.describe(self.rows[index])}”?"):
            try:
                self.save(self.rows[:index] + self.rows[index + 1:])
            except ValueError as error:
                messagebox.showerror("Notype", str(error))

    def add(self):
        self.open(None)

    def edit(self):
        if self.chosen() is not None:
            self.open(self.chosen())

    def open(self, index):
        window, frame = dialog(self.page, f"{'Add' if index is None else 'Edit'} {self.noun}")
        values = self.rows[index] if index is not None else ("",) * len(self.fields)
        readers = []
        for (label, kind), value in zip(self.fields, values):
            ttk.Label(frame, text=label).pack(anchor="w", pady=px(6, 4))
            if kind == "text":
                box = theme.text(frame, 4, (SANS, 10), width=56)
                box.insert("1.0", value)
                box.master.pack(fill="x")
                readers.append(lambda box=box: box.get("1.0", "end-1c"))
                first = box
            else:
                variable = tk.StringVar(value=value)
                line = ttk.Frame(frame)
                line.pack(fill="x")
                first = theme.entry(line, variable, width=40)
                first.pack(side="left", fill="x", expand=True)
                if kind == "shortcut":
                    theme.button(line, "Record", lambda variable=variable: self.record(window, variable)).pack(
                        side="left", padx=px(8, 0))
                readers.append(variable.get)
            if len(readers) == 1:
                first.focus_set()
        problem = theme.wrapped(frame, "", "Hint.")
        problem.pack(fill="x", pady=px(8, 0))

        def accept(_event=None):
            row = tuple(read().strip() for read in readers)
            rows = list(self.rows)
            if row in rows and (index is None or rows[index] != row):
                problem.configure(text=f"This {self.noun} is already in your list.")
                return
            if index is None:
                rows.append(row)
            else:
                rows[index] = row
            try:
                self.save(rows)
            except ValueError as error:
                problem.configure(text=str(error))
                return
            window.destroy()
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=px(14, 0))
        theme.button(buttons, "Save", accept, "Primary.").pack(side="right")
        theme.button(buttons, "Cancel", window.destroy).pack(side="right", padx=px(8))
        return window, accept

    def import_file(self):
        path = filedialog.askopenfilename(title=f"Import {self.noun}s", filetypes=[("CSV or text", "*.csv *.txt *.tsv"), ("All files", "*.*")])
        if not path:
            return
        try:
            with open(path, "rb") as file:
                data = file.read(IMPORT_BYTES + 1)
            if len(data) > IMPORT_BYTES:
                raise ValueError("This file is too large. Split it into files under 2 MB.")
            rows, bad = parse_import(decode(data), self.needs_both)
        except (OSError, ValueError, csv.Error) as error:
            messagebox.showerror("Notype", str(error) if isinstance(error, ValueError) else "Could not read this file.")
            return
        self.preview(rows, bad)

    def fresh(self, rows):
        """The entries that are not in the list yet. What the user already has always wins."""
        def key(row):
            return (row[0] or row[1]).casefold()
        known, new = {key(row) for row in self.rows}, []
        for row in rows:
            if key(row) not in known:
                known.add(key(row))
                new.append(row)
        return new[:IMPORT_ROWS]

    def preview(self, rows, bad):
        new = self.fresh(rows)
        window, frame = dialog(self.page, f"Import {self.noun}s")
        facts = [f"{len(new)} new"]
        if len(rows) > len(new):
            facts.append(f"{len(rows) - len(new)} skipped, already in your list")
        if bad:
            facts.append(f"{bad} could not be read")
        theme.wrapped(frame, ", ".join(facts) + ". Nothing is added until you choose Import.", "Hint.").pack(fill="x", pady=px(0, 8))
        items = theme.listbox(frame, 12, width=70)
        items.insert("end", *map(self.describe, new))
        items.master.pack(fill="both", expand=True)

        def accept():
            try:
                self.save(self.rows + new)
            except ValueError as error:
                messagebox.showerror("Notype", str(error), parent=window)
                return
            window.destroy()
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=px(14, 0))
        theme.button(buttons, "Import", accept, "Primary.", state="normal" if new else "disabled").pack(side="right")
        theme.button(buttons, "Cancel", window.destroy).pack(side="right", padx=px(8))
        return accept


def changes(before, after):
    """Yield (kind, text) pieces with kind "same", "removed" or "added", word by word."""
    old, new = (re.findall(r"\s*\w+|\s*[^\w\s]|\s+", text) for text in (before, after))
    for operation, a, b, c, d in SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if operation == "equal":
            yield "same", "".join(old[a:b])
            continue
        if b > a:
            yield "removed", "".join(old[a:b])
        if d > c:
            yield "added", "".join(new[c:d])


class Changes:
    """What a rewrite changed, beside the overlay. It appears without taking keyboard focus and leaves by itself."""

    SECONDS = 20

    def __init__(self, root, name, before, after, place, undo):
        self.undo_change = undo
        self.window = window = tk.Toplevel(root, background=theme.EDGE)
        window.withdraw()
        window.overrideredirect(True)
        window.attributes("-topmost", True)
        frame = ttk.Frame(window, padding=px(20, 16))
        frame.pack(fill="both", expand=True, padx=1, pady=1)
        ttk.Label(frame, text=name, style="Heading.TLabel").pack(anchor="w", pady=px(0, 8))
        lines = sum(1 + len(line) // 62 for line in (before + after).split("\n"))
        text = theme.text(frame, min(12, max(2, lines)), (SANS, 11), width=62)
        text.tag_configure("removed", foreground=theme.SOFT, overstrike=True)
        text.tag_configure("added", foreground=theme.GREEN, font=(SANS, 11, "bold"))
        for kind, piece in changes(before, after):
            text.insert("end", piece, kind)
        text.configure(state="disabled")
        text.master.pack(fill="both", expand=True)
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=px(12, 0))
        theme.button(buttons, "Done", self.close, "Primary.").pack(side="right")
        theme.button(buttons, "Undo", self.undo).pack(side="left")
        window.bind("<Escape>", lambda _event: self.close())
        window.update_idletasks()
        window.geometry("+{}+{}".format(*place(window.winfo_reqwidth(), window.winfo_reqheight())))
        window.deiconify()
        self.timer = window.after(self.SECONDS * 1000, self.expire)

    def expire(self):
        x, y = self.window.winfo_pointerxy()
        left, top = self.window.winfo_rootx(), self.window.winfo_rooty()
        if left <= x < left + self.window.winfo_width() and top <= y < top + self.window.winfo_height():
            self.timer = self.window.after(3000, self.expire)  # Someone is reading it.
        else:
            self.close()

    def undo(self):
        self.close()
        self.undo_change()

    def close(self):
        if self.window:
            self.window.after_cancel(self.timer)
            self.window.destroy()
        self.window = None

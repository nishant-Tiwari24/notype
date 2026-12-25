"""The Notes page, the pop-ups around calls and meetings, and the thread that watches for both."""

import ctypes as ct
from ctypes import wintypes as wt
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter.font import Font
import webbrowser

import comtypes

import agenda
from agenda import CalendarError
from audio import SEPARATOR, alert, preferred
import calls
import dictionary
from endpoints import Listener
import meetings
from meetings import NoteTaker, OTHERS, Track, YOU, clock_time
from notes import NoteStore
from settings import forget_secret, load_secret, save_secret
import theme
from theme import GREEN, INK, LINE, MINT, NIGHT, NIGHT_SOFT, NIGHT_TEXT, PAGE, RED, SANS, SOFT, STRONG, px
from windows_input import running_apps, window_metadata

LOOK, REMIND, FETCH = 2, 10, 600  # Seconds between looks at the microphone, the clock and the calendar
SILENT_MINUTES = 25  # Forgotten notes stop by themselves.
STATES = {"recording": "Listening", "writing": "Writing the notes…", "waiting": "Waiting for a service. Notype tries again by itself."}


def round_corners(window):
    window.update_idletasks()
    value = ct.c_int(2)
    ct.WinDLL("dwmapi").DwmSetWindowAttribute(wt.HWND(ct.windll.user32.GetAncestor(window.winfo_id(), 2)), 33, ct.byref(value), 4)


def when(moment, now=None):
    moment, now = datetime.fromtimestamp(moment), datetime.fromtimestamp(now or time.time())
    days = (moment.date() - now.date()).days
    day = {0: "today", 1: "tomorrow", -1: "yesterday"}.get(days) or moment.strftime("%A" if 0 < days < 7 else "%b %d")
    return f"{day} {moment:%H:%M}"


def wait_text(seconds):
    minutes = max(1, round(seconds / 60))
    return f"in {minutes} minute{'s' * (minutes != 1)}" if minutes < 90 else f"in {round(minutes / 60)} hours"


class Prompt:
    """A black card near the notch with a question and its buttons. It never takes keyboard focus and leaves by itself."""

    def __init__(self, root, title, text, buttons, seconds, place, ended=lambda: None):
        """buttons: (label, command, style), the main one first. ended runs when nobody answered."""
        self.ended = ended
        self.window = window = tk.Toplevel(root, background=NIGHT)
        window.withdraw()
        window.overrideredirect(True)
        window.attributes("-topmost", True, "-alpha", 0.0)
        frame = ttk.Frame(window, style="Night.TFrame", padding=px(26, 18, 26, 20))
        frame.pack(fill="both", expand=True)
        theme.headline(frame, title, 30).pack(anchor="w")
        ttk.Label(frame, text=text, style="Night.TLabel", wraplength=px(420), justify="left").pack(anchor="w", pady=px(4, 16))
        row = ttk.Frame(frame, style="Night.TFrame")
        row.pack(fill="x")
        for label, command, style in buttons:
            theme.button(row, label, lambda command=command: self.choose(command), style).pack(side="left", padx=px(0, 8))
        round_corners(window)
        x, y = place(max(window.winfo_reqwidth(), px(340)), window.winfo_reqheight())
        window.geometry(f"{max(window.winfo_reqwidth(), px(340))}x{window.winfo_reqheight()}+{x}+{y}")
        window.deiconify()
        # Titles of meetings are nobody else's business while the screen is shared.
        ct.windll.user32.SetWindowDisplayAffinity(wt.HWND(ct.windll.user32.GetAncestor(window.winfo_id(), 2)), 0x11)

        def arrive(progress):
            window.attributes("-alpha", progress)
            window.geometry(f"+{x}+{round(y - px(14) * (1 - progress))}")
        theme.animate(window, 200, arrive)
        self.timer = window.after(int(seconds * 1000), self.expire)

    def choose(self, command):
        self.close()
        if command:
            command()

    def expire(self):
        x, y = self.window.winfo_pointerxy()
        left, top = self.window.winfo_rootx(), self.window.winfo_rooty()
        if left <= x < left + self.window.winfo_width() and top <= y < top + self.window.winfo_height():
            self.timer = self.window.after(2000, self.expire)  # Someone is about to click.
        else:
            self.choose(self.ended)

    def close(self):
        if self.window:
            self.window.after_cancel(self.timer)
            self.window.destroy()
        self.window = None


class Pill:
    """Always in sight while notes are being taken: the time, who is heard, and Finish. Drag it anywhere."""

    def __init__(self, root, tracks, finish):
        self.tracks, self.finish, self.started, self.dragged = tracks, finish, time.monotonic(), None
        self.window = window = tk.Toplevel(root, background=NIGHT)
        window.withdraw()
        window.overrideredirect(True)
        window.attributes("-topmost", True)
        width, height = px(236, 46)
        self.canvas = canvas = tk.Canvas(window, width=width, height=height, background=NIGHT, highlightthickness=0, borderwidth=0, cursor="hand2")
        canvas.pack()
        middle = height // 2
        self.dot = canvas.create_oval(px(16), middle - px(4), px(24), middle + px(4), fill=RED, outline="")
        self.clock = canvas.create_text(px(34), middle, text="0:00", font=(STRONG, 11), fill=NIGHT_TEXT, anchor="w")
        self.bars = [canvas.create_line(px(96 + 7 * index), middle, px(96 + 7 * index), middle + 1, width=px(3), capstyle="round", fill=color)
                     for index, color in enumerate([MINT] * 3 + [NIGHT_SOFT] * (3 if len(tracks) > 1 else 0))]
        self.edge = width - px(82)
        canvas.create_line(self.edge + px(14), middle, width - px(20), middle, width=px(28), capstyle="round", fill=MINT)
        canvas.create_text((self.edge + width - px(6)) // 2, middle, text="Finish", font=(STRONG, 10), fill="#02342e")
        canvas.bind("<Button-1>", lambda event: setattr(self, "dragged", (event.x, event.y, False)))
        canvas.bind("<B1-Motion>", self.drag)
        canvas.bind("<ButtonRelease-1>", self.release)
        round_corners(window)
        area = wt.RECT()
        ct.windll.user32.SystemParametersInfoW(0x0030, 0, ct.byref(area), 0)  # The screen without the taskbar
        window.geometry(f"{width}x{height}+{area.right - width - px(18)}+{area.bottom - height - px(18)}")
        window.deiconify()
        self.tick()

    def drag(self, event):
        x, y, moved = self.dragged
        if moved or abs(event.x - x) + abs(event.y - y) > px(5):
            self.dragged = x, y, True
            self.window.geometry(f"+{event.x_root - x}+{event.y_root - y}")

    def release(self, event):
        if self.dragged and not self.dragged[2] and event.x >= self.edge:
            self.finish()
        self.dragged = None

    def tick(self):
        if not self.window:
            return
        now, middle = time.monotonic() - self.started, self.canvas.winfo_reqheight() // 2
        self.canvas.itemconfigure(self.clock, text=clock_time(now))
        self.canvas.itemconfigure(self.dot, fill=RED if int(now * 1.2) % 2 == 0 else theme.mix(RED, NIGHT, .5))
        for index, bar in enumerate(self.bars):
            track = self.tracks[index // 3]
            level = track.level if time.monotonic() - track.heard_at < .5 else 0
            tall = max(1, round(px(13) * min(1, level * 3) ** .6 * (1 if index % 3 == 1 else .6)))
            x = self.canvas.coords(bar)[0]
            self.canvas.coords(bar, x, middle - tall, x, middle + tall)
        self.window.after(80, self.tick)

    def close(self):
        if self.window:
            self.window.destroy()
        self.window = None


class Shelf(tk.Canvas):
    """The notes as rows of a title and a date. Click one, or use the arrow keys."""

    def __init__(self, parent, choose):
        super().__init__(parent, background=PAGE, highlightthickness=0, borderwidth=0, height=1, width=1, takefocus=1, yscrollincrement=1)
        self.choose, self.rows, self.current, self.row, self.pointed = choose, [], None, px(58), None
        self.plain, self.strong = Font(self, family=SANS, size=11), Font(self, family=STRONG, size=11)
        self.empty = ""
        for event in ("<Configure>", "<FocusIn>", "<FocusOut>"):
            self.bind(event, lambda _event: self.draw())
        self.bind("<Motion>", lambda event: self.point(self.at(event.y)))
        self.bind("<Leave>", lambda _event: self.point(None))
        self.bind("<Button-1>", self.click)
        self.bind("<MouseWheel>", lambda event: self.yview_scroll(round(-event.delta / 120 * self.row), "units"))
        self.bind("<Up>", lambda _event: self.step(-1))
        self.bind("<Down>", lambda _event: self.step(1))

    def fill(self, rows, current, empty):
        """rows: (title, below it). current: the number of the open one."""
        if (rows, current, empty) != (self.rows, self.current, self.empty):
            self.rows, self.current, self.empty = rows, current, empty
            self.draw()

    def at(self, y):
        place = int(self.canvasy(y)) // self.row
        return place if 0 <= place < len(self.rows) else None

    def point(self, place):
        if place != self.pointed:
            self.pointed = place
            self.configure(cursor="" if place is None else "hand2")
            self.draw()

    def click(self, event):
        self.focus_set()
        if (place := self.at(event.y)) is not None:
            self.choose(place)

    def step(self, amount):
        if self.rows:
            place = max(0, min(len(self.rows) - 1, (self.current or 0) + amount))
            self.choose(place)
            top, height = place * self.row, max(1, len(self.rows) * self.row)
            if top < self.canvasy(0) or top + self.row > self.canvasy(self.winfo_height()):
                self.yview_moveto(max(0, top - self.winfo_height() // 2) / height)
        return "break"

    def draw(self):
        width, focused = self.winfo_width(), self.focus_displayof() is self
        self.delete("all")
        if not self.rows:
            self.create_text(0, px(12), text=self.empty, font=(SANS, 10), fill=SOFT, anchor="nw", width=width - px(8))
        for place, (title, below) in enumerate(self.rows):
            y, chosen = place * self.row, place == self.current
            self.create_line(0, y, width, y, fill=LINE)
            font = self.strong if chosen else self.plain
            shown = title
            while font.measure(shown) > width - px(20) and len(shown) > 2:
                shown = shown[:-2].rstrip("…") + "…"
            left = px(14) if chosen else px(2)
            if chosen:
                self.create_line(px(2), y + px(14), px(2), y + self.row - px(12), fill=GREEN if focused else INK, width=px(3))
            self.create_text(left, y + px(20), text=shown, font=font, fill=INK if chosen or place == self.pointed else theme.mix(INK, SOFT, .5), anchor="w")
            self.create_text(left, y + px(39), text=below, font=(SANS, 9), fill=SOFT, anchor="w")
        self.configure(scrollregion=(0, 0, width, max(len(self.rows) * self.row, self.winfo_height())))


class MeetingDesk:
    def __init__(self, app):
        self.app, self.store = app, NoteStore()
        self.watch, self.reminders = calls.Watch(), agenda.Reminders()
        self.agenda, self.problem, self.fetched = [], "", 0.0
        self.notes, self.shown, self.filtered = {}, None, []
        self.taker, self.listeners, self.pill, self.prompt = None, [], None, None
        self.work, self.closed = queue.Queue(), threading.Event()
        self.keys, self.busy = None, set()  # busy: notes that somebody is writing at this moment
        self.refused = 0  # How often in a row the calendar turned Notype away
        self.copied = 0  # Clipboard looks left while a private link is awaited

    def start(self):
        self.keys = self.app.provider_keys(self.app.settings)
        threading.Thread(target=self.run, name="Meetings", daemon=True).start()
        threading.Thread(target=self.catch_up, name="Unfinished notes", daemon=True).start()

    def tell(self, name, data=None):
        self.app.messages.put(("meeting", (name, data)))

    # --- Watching, on a thread of its own

    def run(self):
        comtypes.CoInitialize()  # For asking who uses the microphone
        for note in self.store.load():
            self.tell("loaded", note)
        self.tell("list")
        remind = fetch = 0.0
        while not self.closed.wait(LOOK):
            now, settings = time.time(), self.app.settings
            try:
                if settings.detect_calls or self.taker:
                    users = calls.microphone_users()
                    titles = [window_metadata((app.handle,))[1] for app in running_apps() if app.name.lower().startswith(calls.BROWSERS)] if any(
                        user.startswith(calls.BROWSERS) for user in users) else []
                    if event := self.watch.look(users, titles, now):
                        self.tell(event, self.watch.source)
                if now >= fetch or not self.work.empty():
                    while not self.work.empty():
                        self.work.get()
                    fetch = now + (FETCH if self.refresh(now) else FETCH / 5)
                if now >= remind:
                    remind = now + REMIND
                    for kind, meeting in self.reminders.due(self.agenda, now, settings.remind_minutes):
                        self.tell(kind, meeting)
            except Exception:  # One bad look must never end the watching.
                continue

    def refresh(self, now):
        kind = self.app.settings.calendar
        if not kind:
            self.agenda, self.problem = [], ""
            return True
        try:
            secret = load_secret("calendar")
            if not secret:
                raise CalendarError("The calendar's link is gone from this PC. Connect it again.")
            self.agenda = (agenda.from_google if kind == "google" else agenda.from_link)(secret, now)
            self.problem, self.fetched, self.refused = "", now, 0
        except CalendarError as error:
            self.problem = str(error)
            if getattr(error, "status", None) in agenda.REFUSED:
                self.refused += 1
                if self.refused == 2:  # Without this, the reminders would just stop.
                    self.tell("lost")
        self.tell("agenda")
        return not self.problem

    def catch_up(self):
        """Finish notes that a crash, a missing connection or a used up allowance left open."""
        while not self.closed.is_set():
            for note in self.store.load():
                if self.closed.is_set():
                    return
                if note.state != "ready" and note.id not in self.busy and self.keys[0]:
                    settings = self.app.settings
                    taker = NoteTaker(note, [], self.store, settings, self.keys, lambda note: self.tell("note", note))
                    taker.abandoned = self.closed
                    taker.complete()
            self.closed.wait(FETCH)

    # --- What happens on the app's own thread

    def handle(self, name, data):
        if name == "loaded":
            self.notes.setdefault(data.id, data)
        elif name == "list":
            self.fill()
        elif name == "note":
            self.changed(data)
        elif name == "agenda":
            self.show_agenda()
        elif name == calls.STARTED:
            self.call_started(data)
        elif name == calls.ENDED:
            self.call_ended()
        elif name in ("soon", "now"):
            self.remind(name, data)
        elif name == "lost":
            self.ask("Your calendar *stopped.*", f"{self.problem} Until then I can't remind you of meetings.",
                     (("Connect again", self.open_settings, "Mint."), ("Later", None, "")), 60)
        elif name == "connected":
            self.connected(*data)
        elif name == "not_connected":
            self.connect_button.configure(state="normal")
            messagebox.showerror("Notype", data)

    def ask(self, title, text, buttons, seconds, ended=lambda: None):
        if self.prompt:
            self.prompt.close()
        if self.app.settings.alert_sounds:
            alert(self.app.settings.alert_volume, "question")
        self.prompt = Prompt(self.app.root, title, text, buttons, seconds, self.app.beside_overlay, ended)

    def ignored(self):
        return {name.strip().casefold() for name in self.app.settings.calls_ignored.split(",") if name.strip()}

    def call_started(self, source):
        if self.taker:
            if self.prompt:
                self.prompt.close()  # The call goes on after all.
            return
        if not self.app.settings.detect_calls or source.casefold() in self.ignored():
            return
        meeting = agenda.current(self.agenda, time.time())
        about = f"{meeting.title}, on {source}." if meeting else f"Notype noticed a call on {source}."
        self.ask("You're in a *call.*", about + " Shall I take notes? Tell the others that you do.",
                 (("Take notes", lambda: self.take(source, meeting), "Mint."), ("Not now", None, ""),
                  (f"Never for {source}", lambda: self.ignore(source), "")), 45)

    def ignore(self, source):
        names = ", ".join(filter(None, (self.app.settings.calls_ignored.strip().strip(","), source)))
        try:
            self.app.save_now(calls_ignored=names)
            self.app.options["calls_ignored"].set(names)
        except ValueError as error:
            messagebox.showerror("Notype", str(error))

    def call_ended(self):
        if self.taker and self.taker.note.source:
            if self.watch.source:
                return
            if time.monotonic() - self.taker.tracks[1].spoke_at < 20:  # Some apps let go of the microphone while it is muted.
                self.app.root.after(5000, self.call_ended)
                return
            self.ask("The call is *over.*", "Your notes finish by themselves in a moment.",
                     (("Finish now", self.finish, "Mint."), ("Keep listening", None, "")), 15, self.finish)
        elif self.prompt and not self.taker:
            self.prompt.close()

    def remind(self, kind, meeting):
        if self.prompt and self.prompt.window:  # One question at a time.
            self.app.root.after(2000, self.remind, kind, meeting)
            return
        if time.time() > meeting.end:
            return
        join = lambda: webbrowser.open(meeting.link)
        if kind == "soon":
            self.ask("You have a *meeting.*", f"{meeting.title}, {wait_text(meeting.start - time.time())}.",
                     (("Got it", None, "Mint."), *((("Open the link", join, ""),) if meeting.link else ())), 300)
        elif not self.taker and not self.watch.source:
            self.ask("Your meeting *starts.*", f"{meeting.title}.",
                     (*((("Join", join, "Mint."),) if meeting.link else ()), ("Take notes", lambda: self.take("" if not meeting.link else "Call", meeting), "" if meeting.link else "Mint."), ("Not now", None, "")), 180)

    # --- Taking notes

    def toggle(self):
        self.finish() if self.taker else self.take(self.watch.source)

    def take(self, source="", meeting=None):
        """source names the service of a call. Without one, only the microphone is heard: people in the same room."""
        app = self.app
        if self.taker:
            return
        self.keys = app.provider_keys(app.settings)
        if app.settings.transcription_url == "https://api.groq.com/openai/v1" and not self.keys[0]:
            app.set_status("API key required", "Enter your Groq API key on the Providers page.")
            app.show()
            app.tabs.select(app.providers_page)
            return
        meeting = meeting or agenda.current(self.agenda, time.time())
        note = self.store.new(source=source, planned=meeting.title if meeting else "", people=list(meeting.people) if meeting else [])
        you = Track(YOU if source else "", quietest=.1 if source else .03)
        tracks = [you, Track(OTHERS)] if source else [you]
        wanted = [name.rpartition(SEPARATOR)[0] or name for name in preferred(app.settings.microphone)]
        # What is dictated during a call goes to the field it was meant for, not into the notes.
        self.listeners = [Listener(lambda pcm: you.feed(bytes(len(pcm)) if app.recorder is not None else pcm), wanted=wanted)]
        if source:
            self.listeners.append(Listener(tracks[1].feed, playing=True))
        hint = ", ".join((*note.people, *dictionary.terms(app.settings.vocabulary)))[:600]
        self.busy.add(note.id)  # Before it is saved, or catch_up could take it for an unfinished one.
        self.store.save(note)
        self.notes[note.id] = note
        self.taker = NoteTaker(note, tracks, self.store, app.settings, self.keys, lambda note: self.tell("note", note), hint).start()
        self.pill = Pill(app.root, tracks, self.finish)
        self.shown = note
        self.fill()
        self.check_silence()

    def check_silence(self):
        if not self.taker:
            return
        if time.monotonic() - max(track.spoke_at for track in self.taker.tracks) > SILENT_MINUTES * 60:
            self.finish()
        else:
            self.app.root.after(5000, self.check_silence)

    def finish(self):
        taker, listeners, self.taker, self.listeners = self.taker, self.listeners, None, []
        if not taker:
            return
        self.pill.close()
        if self.prompt:
            self.prompt.close()
        taker.note.seconds = time.monotonic() - taker.tracks[0].started
        taker.note.state = "writing"

        def end():
            for listener in listeners:
                listener.close()
            taker.finish()
        threading.Thread(target=end, daemon=True).start()
        self.app.set_status("Writing your notes", "They appear on the Notes page in a moment.") if not self.app.processing else None
        self.fill()

    def changed(self, note):
        before = self.notes.get(note.id)
        if before is None and note is not self.shown:
            return  # Deleted in the meantime
        self.notes[note.id] = note
        if note.state in ("ready", "waiting"):
            self.busy.discard(note.id)
        if note.state == "ready" and getattr(note, "told", None) is None:
            note.told = True
            self.app.set_status("Ready to dictate", "Your notes are ready.") if not self.app.processing and not self.app.recorder else None
            self.ask("Your notes are *ready.*", note.title + ".", (("Open them", lambda: self.open(note), "Mint."), ("Later", None, "")), 12)
        self.fill()

    def open(self, note):
        self.shown = note
        self.app.show()
        self.app.tabs.select(self.page)
        self.fill()

    # --- The Notes page

    def build_page(self, container, page):
        self.page = container
        header = self.app.headers[container]
        self.room_button = theme.button(header, "In the room", lambda: self.take(""))
        self.room_button.pack(side="right", anchor="s", padx=px(8))
        self.call_button = theme.button(header, "In a call", lambda: self.finish() if self.taker else self.take(self.watch.source or "Call"), "Primary.")
        self.call_button.pack(side="right", anchor="s")
        self.take_label = theme.label(header, "Take notes", "Hint.")
        self.take_label.pack(side="right", anchor="s", padx=px(0, 12), pady=px(0, 8))
        top = ttk.Frame(page)
        top.pack(fill="x", pady=px(0, 14))
        self.connect = theme.button(top, "Connect my calendar", self.open_settings)
        self.connect.pack(side="right", padx=px(12, 0))
        self.next = theme.wrapped(top, "", "Hint.")
        self.next.pack(side="left", fill="x", expand=True)
        body = ttk.Frame(page)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=2, uniform="notes")
        body.columnconfigure(1, weight=5, uniform="notes")
        body.rowconfigure(0, weight=1)
        side = ttk.Frame(body)
        side.grid(row=0, column=0, sticky="nsew", padx=px(0, 18))
        self.query = tk.StringVar()
        theme.search(side, self.query).pack(fill="x", pady=px(0, 8))
        self.query.trace_add("write", lambda *_: self.fill())
        self.list = Shelf(side, self.chosen)
        self.list.pack(fill="both", expand=True)
        main = ttk.Frame(body)
        main.grid(row=0, column=1, sticky="nsew")
        self.title = tk.StringVar()
        self.title_entry = ttk.Entry(main, textvariable=self.title, style="Title.TEntry", font=(theme.SERIF, 22))
        self.about = theme.label(main, "", "Hint.")
        self.actions = actions = ttk.Frame(main)  # These appear with the first note, in show_note.
        theme.button(actions, "Copy", self.copy, "Primary.").pack(side="left", padx=px(0, 6))
        theme.button(actions, "Save as…", self.export).pack(side="left", padx=px(0, 6))
        self.view_button = theme.button(actions, "Show transcript", self.switch)
        self.view_button.pack(side="left")
        theme.button(actions, "Delete", self.delete, "Danger.").pack(side="right")
        self.text = theme.text(main, 5, (SANS, 11), "Press “In a call” to note a call on this PC, or “In the room” to note people around you. "
                               "Notype writes the summary, the decisions and who does what.")
        self.text.tag_configure("heading", font=(STRONG, 11), foreground=INK)
        self.text.tag_configure("point", lmargin2=px(12))
        self.text.master.pack(fill="both", expand=True)
        self.transcript = False
        for widget in (self.title_entry, self.text):
            widget.bind("<FocusOut>", self.save_edits, add="+")
        self.fill()
        self.show_agenda()

    def fill(self):
        """Show the list again, and the chosen note."""
        words = self.query.get().casefold().split()
        found = sorted(self.notes.values(), key=lambda note: note.created, reverse=True)
        self.filtered = [note for note in found if all(word in " ".join((note.title, note.text, *(line.text for line in note.lines))).casefold() for word in words)]
        if self.shown not in self.filtered:
            self.shown = self.filtered[0] if self.filtered else None
        self.fill_list()
        busy = self.taker is not None
        self.call_button.configure(text="Finish notes" if busy else "In a call")
        self.take_label.configure(text="" if busy else "Take notes")
        self.room_button.pack_forget() if busy else self.room_button.pack(side="right", anchor="s", padx=px(8), before=self.call_button)
        self.show_note()

    def fill_list(self):
        rows = [(note.title or note.planned or STATES.get(note.state, "Notes").split(".")[0], when(note.created).capitalize()) for note in self.filtered]
        self.list.fill(rows, self.filtered.index(self.shown) if self.shown else None, "Nothing has these words." if self.notes else
                       "Your meetings and conversations appear here. They stay on this PC, encrypted.")

    def chosen(self, place):
        self.save_edits()
        self.shown = self.filtered[place]
        self.fill_list()
        self.show_note()

    def show_note(self):
        note, typing = self.shown, self.app.root.focus_displayof() if self.app.root.winfo_viewable() else None
        if typing in (self.text, self.title_entry) and getattr(self, "drawn", None) == (note.id if note else None, note and note.state):
            return  # Never replace what the user is editing.
        self.drawn = (note.id if note else None, note and note.state)
        if note:
            self.actions.pack(side="bottom", fill="x", pady=px(12, 0), before=self.text.master)
            self.title_entry.pack(fill="x", before=self.text.master)
            self.about.pack(anchor="w", pady=px(2, 8), before=self.text.master)
        else:
            for widget in (self.actions, self.title_entry, self.about):
                widget.pack_forget()
        ready = bool(note) and note.state == "ready"
        self.title_entry.configure(state="normal")
        self.title.set(note.title or note.planned or ("" if ready else "New notes") if note else "")
        self.title_entry.configure(state="normal" if ready else "disabled")
        parts = [when(note.created).capitalize(), clock_time(note.seconds) if note.seconds else "", note.source if note.source != "Call" else "Call",
                 STATES.get(note.state, "")] if note else []
        self.about.configure(text="   ".join(filter(None, parts)))
        transcript = bool(note) and (self.transcript or not ready)
        self.view_button.configure(text="Show notes" if self.transcript else "Show transcript", state="normal" if ready else "disabled")
        self.text.configure(state="normal")
        end = self.text.yview()[1] >= .99
        self.text.delete("1.0", "end")
        if note:
            shown = meetings.transcript(note.lines) if transcript else note.text
            if transcript and not shown:
                shown = "The first words appear here after about a minute of talking." if note.state == "recording" else ""
            for line in shown.splitlines(keepends=True):
                self.text.insert("end", line, "heading" if line.strip() in meetings.HEADINGS.values() else "point" if line.startswith("- ") else ())
        if transcript and end and not ready:
            self.text.see("end")
        self.text.configure(state="normal" if ready and not transcript else "disabled")

    def switch(self):
        self.save_edits()
        self.transcript = not self.transcript
        self.show_note()

    def save_edits(self, _event=None):
        note = self.shown
        if not note or note.state != "ready" or note.id not in self.notes:
            return
        title, text = self.title.get().strip() or note.title, note.text if self.transcript else self.text.get("1.0", "end-1c").strip()
        if (title, text) != (note.title, note.text):
            note.title, note.text, note.edited = title, text, True
            try:
                self.store.save(note)
            except OSError:
                self.app.detail.set("Your change to the notes could not be saved.")
            self.fill_list()

    def content(self):
        self.save_edits()
        note = self.shown
        body = meetings.transcript(note.lines) if self.transcript or note.state != "ready" else note.text
        return f"{note.title or note.planned or 'Notes'}\n{when(note.created).capitalize()}\n\n{body}\n"

    def copy(self):
        if self.shown:
            self.app.copy(self.content())

    def export(self):
        if not self.shown:
            return
        name = "".join(letter for letter in self.shown.title if letter.isalnum() or letter in " -")[:60].strip() or "Notes"
        path = filedialog.asksaveasfilename(parent=self.app.root, initialfile=name + ".txt", defaultextension=".txt",
                                            filetypes=(("Text", "*.txt"), ("Markdown", "*.md")))
        if path:
            try:
                with open(path, "w", encoding="utf-8") as file:
                    file.write(self.content())
            except OSError:
                messagebox.showerror("Notype", "Could not save the notes there.")

    def delete(self):
        note = self.shown
        if not note or not messagebox.askyesno("Notype", "Delete these notes and their transcript? This cannot be undone."):
            return
        if self.taker and self.taker.note is note:
            self.taker.abandon()
            for listener in self.listeners:
                threading.Thread(target=listener.close, daemon=True).start()
            self.pill.close()
            self.taker, self.listeners = None, []
        self.notes.pop(note.id, None)
        self.shown = None
        try:
            self.store.delete(note.id)
        except OSError:
            messagebox.showerror("Notype", "Could not delete the notes.")
        self.fill()

    # --- The calendar

    def show_agenda(self):
        now, settings = time.time(), self.app.settings
        meeting = agenda.following(self.agenda, now)
        if not settings.calendar:
            text = "Connect your calendar, and Notype reminds you before each meeting."
        elif self.problem:
            text = "Calendar: " + self.problem
        else:
            text = f"Next: {meeting.title}, {when(meeting.start)}" if meeting else "No meetings in the next days."
        self.next.configure(text=text)
        self.connect.pack_forget() if settings.calendar else self.connect.pack(side="right", padx=px(12, 0), before=self.next)
        if hasattr(self, "status_card"):
            if settings.calendar:
                checked = f" Last checked {when(self.fetched)}." if self.fetched else ""
                count = len([1 for item in self.agenda if item.start > now])
                state = self.problem or f"{count or 'No'} meeting{'s' * (count != 1)} in the next days." + checked
            else:
                state = "Not connected yet."
            self.status_card.itemconfigure(self.status_row.hint, text=state)
            self.status_card.arrange()
            for button in self.status_buttons:
                button.configure(state="normal" if settings.calendar else "disabled")

    def build_settings(self, container, page):
        app, self.settings_page = self.app, container
        card = theme.section(page, "Calls and meetings")
        app.check(card, "Offer to take notes when a call starts", "detect_calls",
                  "Notype sees on this PC when Zoom, Teams, Google Meet and other calling apps use your microphone. It never records unless you say so.")
        app.entry(card, "Never ask for", "calls_ignored", "For example Discord, Slack.")
        app.number(card, "Remind me before a meeting (minutes)", "remind_minutes", 0, 120, 5, "0 turns reminders off.")
        card = self.status_card = theme.section(page, "Your calendar", "Read only. Notype never changes it, and it stays between you and your calendar service.")
        self.status_row = card.row("Connection", "Not connected yet.")
        self.status_buttons = (theme.button(card, "Disconnect", self.disconnect, "Danger."), theme.button(card, "Check now", lambda: self.work.put(True)))
        for button in self.status_buttons:
            self.status_row.add(button)
        card = theme.section(page, "Connect it the easy way", "Copy your calendar's private link. Notype notices the copied link and does the rest. "
                             "Treat it like a password: whoever has it can read your calendar.")
        row = card.row("Google Calendar", "Choose your calendar on the left, go down to “Integrate calendar”, then copy “Secret address in iCal format”.")
        row.add(theme.button(card, "Open Google Calendar", lambda: self.await_link("https://calendar.google.com/calendar/u/0/r/settings")))
        row = card.row("Outlook", "Under “Publish a calendar” choose yours and “Can view all details”, press Publish, then copy the ICS link.")
        row.add(theme.button(card, "Open Outlook", lambda: self.await_link("https://outlook.live.com/calendar/0/options/calendar/SharedCalendars")))
        row = card.row("Or paste the link here", "Works with any calendar that has an iCal link.")
        self.link = tk.StringVar()
        self.connect_button = row.add(theme.button(card, "Connect", lambda: self.connect_link(self.link.get())))
        row.add(theme.entry(card, self.link, width=26, show="•"))
        card = theme.section(page, "Or sign in with Google", "For techy people: it needs a client of your own, because Notype has no account or server.")
        row = card.row("1. Make a client", "In Google Cloud, enable the Google Calendar API, add yourself as a test user, create an OAuth client "
                       "of the type “Desktop app” and download its JSON.")
        row.add(theme.button(card, "Open Google Cloud", lambda: webbrowser.open("https://console.cloud.google.com/apis/credentials")))
        row = card.row("2. Sign in", "Choose the downloaded file. While your Google project is in testing, Google ends the sign-in after 7 days.")
        row.add(theme.button(card, "Choose the file", self.sign_in))

    def await_link(self, page):
        """Open the calendar's settings, then look for a copied private link for ten minutes."""
        webbrowser.open(page)
        waiting, self.copied = self.copied > 0, 600
        if not waiting:
            self.look_for_link()

    def look_for_link(self):
        if self.copied <= 0 or self.closed.is_set():
            return
        self.copied -= 1
        try:
            text = self.app.root.clipboard_get().strip()
        except tk.TclError:
            text = ""
        if len(text) < 1000 and agenda.LINK.fullmatch(text):
            self.copied = 0
            self.connect_link(text)
        else:
            self.app.root.after(1000, self.look_for_link)

    def open_settings(self):
        self.app.show()
        self.app.tabs.select(self.settings_page)

    def connect_link(self, link):
        self.connect_button.configure(state="disabled")
        self.connect_with("link", lambda: link.strip(), agenda.from_link)

    def connect_with(self, kind, obtain, read):
        def work():
            try:
                secret = obtain()
                found = read(secret, time.time())
                save_secret("calendar", secret)
                self.tell("connected", (kind, found))
            except CalendarError as error:
                self.tell("not_connected", str(error))
            except Exception:
                self.tell("not_connected", "The calendar could not be connected.")
        threading.Thread(target=work, daemon=True).start()

    def connected(self, kind, found):
        self.connect_button.configure(state="normal")
        self.link.set("")
        self.agenda, self.problem, self.fetched = found, "", time.time()
        try:
            self.app.save_now(calendar=kind)
        except ValueError as error:
            messagebox.showerror("Notype", str(error))
            return
        self.show_agenda()
        meeting, minutes = agenda.following(found, time.time()), self.app.settings.remind_minutes
        then = f"Next is {meeting.title}, {when(meeting.start)}." if meeting else "There is nothing in the next days."
        self.ask("Calendar *connected.*", then + (f" I'll tell you {minutes} minutes before." if meeting and minutes else ""), (("Great", None, "Mint."),), 12)

    def sign_in(self):
        path = filedialog.askopenfilename(parent=self.app.root, title="Choose the client file from Google Cloud", filetypes=(("JSON", "*.json"),))
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as file:
                client = agenda.read_client(file.read(100_000))
        except (OSError, UnicodeDecodeError):
            messagebox.showerror("Notype", "Could not read that file.")
            return
        except CalendarError as error:
            messagebox.showerror("Notype", str(error))
            return
        self.connect_with("google", lambda: google_account(client, self.closed), agenda.from_google)

    def disconnect(self):
        if self.app.settings.calendar and messagebox.askyesno("Notype", "Disconnect your calendar and delete its link from this PC?"):
            forget_secret("calendar")
            self.app.save_now(calendar="")
            self.agenda, self.fetched = [], 0.0
            self.show_agenda()

    def close(self):
        self.closed.set()
        self.save_edits()
        for window in (self.prompt, self.pill):
            if window:
                window.close()
        if self.taker:  # What was said is kept, and finished the next time Notype starts.
            for listener in self.listeners:
                listener.close()
            self.taker.abandon()
            self.taker.thread.join(3)
            self.taker.note.state = "waiting"
            self.taker.note.seconds = time.monotonic() - self.taker.tracks[0].started
            self.taker.collect(everything=True)
            self.store.save(self.taker.note)


def google_account(client, closed, seconds=300):
    """Let the user sign in with their browser. The answer comes back to a port on this PC that is open only meanwhile."""
    answers = []

    class Answer(BaseHTTPRequestHandler):
        timeout = 5

        def do_GET(self):
            if "state=" in self.path:
                answers.append(self.path)
            self.send_response(200 if answers else 404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write("<title>Notype</title><p style='font:20px Georgia;margin:3em'>You can close this page and go back to Notype.</p>".encode())

        def log_message(self, *_):
            pass
    with ThreadingHTTPServer(("127.0.0.1", 0), Answer) as server:  # Browsers also open connections that stay silent, and one must not block the other.
        server.timeout = .2
        attempt = agenda.SignIn(client, server.server_port)
        webbrowser.open(attempt.address)
        until = time.monotonic() + seconds
        while not answers and time.monotonic() < until and not closed.is_set():
            server.handle_request()
    if not answers:
        raise CalendarError("Google sign-in was not completed.")
    return attempt.finish(answers[0])

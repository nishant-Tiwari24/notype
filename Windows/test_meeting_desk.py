"""The pop-ups and controls around calls and meetings, with a stand-in for the app and invented meetings."""

from pathlib import Path
import queue
import socket
import tempfile
import time
import tkinter as tk
from tkinter import ttk
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import agenda
from agenda import CalendarError, Meeting
import calls
import meeting_desk
from meeting_desk import MeetingDesk, google_account, wait_text, when
import meetings
from notes import NoteStore
from provider import ProviderError
from settings import Settings
import theme


class DeskTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for change in (patch.object(meeting_desk, "NoteStore", lambda: NoteStore(Path(folder.name))), patch.object(meeting_desk, "Listener"),
                       patch.object(theme, "motion_enabled", return_value=False), patch.object(meeting_desk, "Prompt"),
                       patch.object(meeting_desk, "Pill"), patch("provider.request_json", side_effect=ProviderError("synthetic outage", 503))):
            change.start()
            self.addCleanup(change.stop)
        theme.apply(self.root)
        self.app = SimpleNamespace(settings=Settings(alert_sounds=False), messages=queue.Queue(), root=self.root, headers={}, recorder=None, processing=False,
                                   provider_keys=lambda settings: ("key", "key", "", ()), set_status=Mock(), show=Mock(), tabs=Mock(), beside_overlay=None,
                                   options={"calls_ignored": tk.StringVar(self.root)}, detail=Mock(), copy=Mock())
        self.app.save_now = lambda **changes: vars(self.app.settings).update(changes)
        self.desk = MeetingDesk(self.app)
        self.addCleanup(self.desk.close)
        page, body = ttk.Frame(self.root), ttk.Frame(self.root)
        self.app.headers[page] = ttk.Frame(self.root)
        self.desk.build_page(page, body)

    def asked(self):
        """The latest pop-up as (title, text, {label: command})."""
        title, text, buttons = meeting_desk.Prompt.call_args.args[1:4]
        return title, text, {label: command for label, command, _style in buttons}

    def drain(self):
        while not self.app.messages.empty():
            _, (name, data) = self.app.messages.get()
            self.desk.handle(name, data)

    def test_a_call_offers_notes_even_without_a_calendar_and_never_records_by_itself(self):
        self.desk.handle(calls.STARTED, "Zoom")
        title, text, buttons = self.asked()
        self.assertIn("call", title)
        self.assertIn("Zoom", text)
        self.assertIsNone(self.desk.taker)
        meeting_desk.Listener.assert_not_called()
        buttons["Take notes"]()
        self.assertEqual([track.speaker for track in self.desk.taker.tracks], ["You", "Others"])
        self.assertEqual(meeting_desk.Listener.call_count, 2)

    def test_the_calendar_names_the_call(self):
        now = time.time()
        self.desk.agenda = [Meeting("1", "Lantern plan", now + 60, now + 3600, "", ("Wren",))]
        self.desk.handle(calls.STARTED, "Teams")
        _, text, buttons = self.asked()
        self.assertIn("Lantern plan, on Teams", text)
        buttons["Take notes"]()
        self.assertEqual((self.desk.taker.note.planned, self.desk.taker.note.people), ("Lantern plan", ["Wren"]))

    def test_never_for_this_app(self):
        self.desk.handle(calls.STARTED, "Discord")
        self.asked()[2]["Never for Discord"]()
        meeting_desk.Prompt.reset_mock()
        self.desk.handle(calls.STARTED, "Discord")
        self.app.settings.detect_calls = False
        self.desk.handle(calls.STARTED, "Zoom")
        meeting_desk.Prompt.assert_not_called()

    def test_reminders_say_when_and_offer_the_link(self):
        meeting = Meeting("1", "Lantern plan", time.time() + 1800, time.time() + 3600, "https://meet.google.com/abc-defg-hij")
        self.desk.handle("soon", meeting)
        title, text, buttons = self.asked()
        self.assertEqual((title, text), ("You have a *meeting.*", "Lantern plan, in 30 minutes."))
        with patch.object(meeting_desk.webbrowser, "open") as opened:
            buttons["Open the link"]()
        opened.assert_called_once_with(meeting.link)

    def test_a_reminder_needs_no_link_and_waits_for_an_open_question(self):
        meeting = Meeting("1", "Lantern plan", time.time() + 1800, time.time() + 3600)
        self.desk.prompt = Mock(window=object())
        self.desk.handle("soon", meeting)
        meeting_desk.Prompt.assert_not_called()
        self.desk.prompt = None
        for kind, expected in (("soon", ["Got it"]), ("now", ["Take notes", "Not now"])):
            self.desk.remind(kind, meeting)
            self.assertEqual(list(self.asked()[2]), expected)
            self.desk.prompt = None

    def test_notes_end_with_the_call_but_not_in_the_room(self):
        self.desk.take("Zoom")
        note = self.desk.taker.note
        self.desk.handle(calls.ENDED, "")
        meeting_desk.Prompt.assert_not_called()  # The others spoke a moment ago, so the microphone is only muted.
        self.desk.taker.tracks[1].spoke_at -= 60
        self.desk.handle(calls.ENDED, "")
        meeting_desk.Prompt.call_args.args[6]()  # Nobody answers.
        self.assertIsNone(self.desk.taker)
        self.assertIn(note.state, ("writing", "ready"))
        meeting_desk.Prompt.reset_mock()
        self.desk.take("")
        self.assertEqual([track.speaker for track in self.desk.taker.tracks], [""])
        self.desk.handle(calls.ENDED, "")
        meeting_desk.Prompt.assert_not_called()
        self.assertIsNotNone(self.desk.taker)

    def test_dictation_during_a_call_stays_out_of_the_notes(self):
        self.desk.take("Zoom")
        hear, you = meeting_desk.Listener.call_args_list[0].args[0], self.desk.taker.tracks[0]
        with patch.object(you, "feed") as feed:
            hear(b"\1\2")
            self.app.recorder = object()
            hear(b"\1\2")
        self.assertEqual([call.args[0] for call in feed.call_args_list], [b"\1\2", b"\0\0"])

    def test_closing_the_app_keeps_what_was_said(self):
        self.desk.take("")
        self.desk.taker.tracks[0].ready = [(1.0, b"\1\2" * meetings.RATE)]
        note = self.desk.taker.note
        self.desk.close()
        saved, = self.desk.store.load()
        self.assertEqual((saved.id, saved.state), (note.id, "waiting"))
        self.assertEqual(len(list(self.desk.store.sounds(note.id))), 1)

    def test_deleted_notes_do_not_come_back(self):
        self.desk.take("")
        taker = self.desk.taker
        with patch.object(meeting_desk.messagebox, "askyesno", return_value=True):
            self.desk.delete()
        taker.save()
        self.drain()
        self.assertEqual((self.desk.store.load(), self.desk.notes, self.desk.taker), ([], {}, None))

    def test_edits_are_kept_and_searching_finds_the_transcript(self):
        for title in ("Tea", "Lanterns"):
            note = self.desk.store.new(title=title, text="Summary", state="ready")
            note.lines = [meetings.Line(0, "You", f"about {title} and wax", 1)]
            self.desk.notes[note.id] = note
        self.desk.query.set("lanterns wax")
        self.assertEqual([note.title for note in self.desk.filtered], ["Lanterns"])
        self.desk.text.insert("end", " and more")
        self.desk.save_edits()
        self.assertEqual(self.desk.store.load()[0].text, "Summary and more")
        self.desk.switch()
        self.desk.save_edits()  # The transcript on screen must not replace the notes.
        self.assertEqual(self.desk.shown.text, "Summary and more")

    def test_a_calendar_that_fails_is_explained(self):
        self.app.settings.calendar = "link"
        with patch.object(meeting_desk, "load_secret", return_value="https://calendar.example/x.ics"), \
             patch.object(agenda, "from_link", side_effect=CalendarError("The calendar could not be reached.")):
            self.assertFalse(self.desk.refresh(0))
        self.drain()
        self.assertEqual(self.desk.next.cget("text"), "Calendar: The calendar could not be reached.")

    def test_only_a_calendar_link_is_taken_from_the_clipboard(self):
        self.desk.connect_link = Mock()
        self.desk.app = SimpleNamespace(root=Mock())
        for text, taken in (("a private message", 0), ("https://calendar.google.com/calendar/ical/x/private-0a1b/basic.ics", 1)):
            self.desk.copied = 5
            self.desk.app.root.clipboard_get.return_value = text
            self.desk.look_for_link()
            self.assertEqual(self.desk.connect_link.call_count, taken)
        self.desk.app = self.app


    def test_a_calendar_that_stops_answering_for_good_is_said_once(self):
        self.app.settings.calendar = "google"
        gone = meeting_desk.CalendarError("Synthetic refusal.")
        gone.status = 400
        with patch.object(meeting_desk, "load_secret", return_value="secret"), patch("agenda.from_google", side_effect=meeting_desk.CalendarError("offline")) as read:
            for _ in range(3):
                self.desk.refresh(0)  # Only offline
            read.side_effect = gone
            self.desk.refresh(0)
            self.drain()
            meeting_desk.Prompt.assert_not_called()
            for _ in range(3):
                self.desk.refresh(0)
            self.drain()
        meeting_desk.Prompt.assert_called_once()
        title, text, buttons = self.asked()
        self.assertIn("Synthetic refusal.", text)
        self.desk.settings_page = "calendar page"
        buttons["Connect again"]()
        self.app.tabs.select.assert_called_with("calendar page")


class SmallTests(unittest.TestCase):
    def test_times_in_words(self):
        now = time.mktime((2026, 1, 5, 9, 0, 0, 0, 0, -1))
        self.assertEqual([when(now + hours * 3600, now) for hours in (1, 25, 73)], ["today 10:00", "tomorrow 10:00", "Thursday 10:00"])
        self.assertEqual([wait_text(seconds) for seconds in (1800, 61, 7200)], ["in 30 minutes", "in 1 minute", "in 2 hours"])

    def test_google_sign_in_comes_back_to_this_pc_only(self):
        from threading import Event, Thread
        from urllib.parse import parse_qs, urlsplit
        from urllib.request import urlopen

        def browser(address):
            asked = {name: values[0] for name, values in parse_qs(urlsplit(address).query).items()}
            back = urlsplit(asked["redirect_uri"])
            self.silent = socket.create_connection((back.hostname, back.port))  # Chrome opens one ahead of time and says nothing on it.
            self.addCleanup(self.silent.close)
            Thread(target=lambda: urlopen(f"{asked['redirect_uri']}?code=x&state={asked['state']}", timeout=5).read(), daemon=True).start()
        with patch.object(meeting_desk.webbrowser, "open", browser), \
             patch("agenda.fetch", return_value=b'{"access_token": "a", "refresh_token": "r"}'):
            self.assertEqual(google_account(("id", "word"), Event(), 10), '["id", "word", "r"]')


if __name__ == "__main__":
    unittest.main()

"""Failed, interrupted and cancelled dictations must never lose words. Synthetic audio and mocked providers only."""

from array import array
import queue
from pathlib import Path
import random
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import app
import audio
import windows_input
from audio import Capture, Microphone
from context import Snapshot
from pipeline import COOLDOWNS, Result
from provider import ProviderError
from settings import Settings

SPEECH = b"\x10\x20" * 8000  # Half a second at 16 kHz
HERE, ELSEWHERE = (1, 2), (9, 9)


class Value:
    def __init__(self, value=""):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class Harness(unittest.TestCase):
    """The app's own pipeline and decisions, without its windows, microphone or keyboard."""

    def setUp(self):
        COOLDOWNS.clear()
        self.addCleanup(COOLDOWNS.clear)
        self.target, self.typed = HERE, []
        self.app = notype = app.Notype.__new__(app.Notype)
        for name in ("root", "tray", "record_button", "overlay", "audio_mute", "media_volume", "runlog", "typewriter", "clipboard", "hotkey",
                     "transcript", "history_list", "wave", "status", "detail", "refresh_runs", "watch_corrections", "stop_playback"):
            setattr(notype, name, MagicMock())
        notype.overlay.notices = []
        notype.overlay.notice.side_effect = lambda title, text, *_: notype.overlay.notices.append((title, text))
        notype.clipboard.paste.side_effect = lambda text, target, *_: bool(target) and not self.typed.append((text, target))
        notype.wave.winfo_viewable.return_value = False
        notype.typewriter.focused_editor.return_value = None
        notype.typewriter.parent.winfo_viewable.return_value = False
        notype.settings = Settings(voice_profile=False, learn_corrections=False, alert_sounds=False)
        notype.keys = [Value("main-key"), Value(), Value("backup-key"), Value(), Value()]
        notype.messages = queue.Queue()
        notype.microphone = Microphone()
        for name in ("instance", "recorder", "active", "current", "waiting", "preview", "watcher", "writer_target", "original_control",
                     "setup_testing", "timer", "release_timer", "pending_start", "pending_mode", "player", "finished_at", "mode",
                     "session", "hold_binding", "toggle_binding", "inserted", "changes", "armed"):
            setattr(notype, name, None)
        notype.attempts, notype.retry_next, notype.last_text, notype.history = 0, False, "", []
        notype.last_spoken = ""
        notype.local_test_active, notype.shown_playback, notype.state = False, (0, 0), "ready"
        for patcher in (patch.object(app, "modifiers_released", return_value=True),
                        patch.object(app, "focused_target", side_effect=lambda: self.target),
                        patch.object(app, "window_metadata", return_value=("notepad", "Untitled")),
                        patch.object(app, "running_apps", return_value=[]),
                        patch.object(app, "strayed", side_effect=lambda snapshot: bool(snapshot.target) and snapshot.target != self.target),
                        patch.object(app, "insertion_target", side_effect=lambda *_: self.target),
                        patch.object(app, "type_text", side_effect=lambda text, target: bool(target) and not self.typed.append((text, target)))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def record(self, chunks=(SPEECH,), **changes):
        """Start a dictation that has already captured this audio."""
        capture = Capture(self.app.microphone, 16000, 10_000_000)
        capture.chunks, capture.bytes_recorded = list(chunks), sum(map(len, chunks))
        self.app.recorder = self.app.microphone.capture = capture
        self.app.session = app.Dictation(capture, self.app.settings, self.app.provider_keys(self.app.settings),
                                         Snapshot(HERE, (1,)), "Global", ahead=SimpleNamespace(finish=lambda: None, cancel=lambda: None),
                                         **changes)
        return capture

    def settle(self):
        """Let the background work finish, then deliver its messages as the window would."""
        for thread in app.threading.enumerate():
            if thread is not app.threading.current_thread() and thread.daemon and "(process)" in thread.name:
                thread.join(5)
        self.app.pump()

    def notices(self):
        return self.app.overlay.notices


class StatusTests(Harness):
    def test_a_slow_tray_never_holds_up_the_notch_and_ends_up_right(self):
        gate, order = threading.Event(), []
        class Tray:
            icon = None
            def __setattr__(self, name, value):
                gate.wait(5)
                order.append((name, value))
                object.__setattr__(self, name, value)
        self.app.tray = Tray()
        self.app.set_status("Listening", "", "recording")
        self.app.set_status("Ready to dictate", "")
        self.app.status.set.assert_called_with("Ready to dictate")
        self.assertEqual(order, [])
        gate.set()
        app.TRAY.submit(int).result(5)
        self.assertEqual((self.app.tray.icon, self.app.tray.title), (app.tray_image("ready"), "Notype — Ready to dictate"))


class LiveWordsTests(Harness):
    def test_the_live_words_stop_with_the_recording(self):
        for end in (lambda: self.app.finish(), lambda: self.app.cancel()):
            live = self.record().live = MagicMock()
            with patch("pipeline.transcribe", return_value="the words"), patch("pipeline.cleanup", return_value="The words."):
                end()
                self.settle()
            live.cancel.assert_called_once()

    def test_the_switch_works_in_the_middle_of_a_dictation(self):
        self.app.live_switch, self.app.options = Value(False), {"live_words": Value()}
        self.app.settings = Settings(live_words="Google", live_service="", languages="en")
        self.app.keys[4].set("synthetic-key")
        self.app.save_now = lambda **changes: setattr(self.app, "settings", app.replace(self.app.settings, **changes))
        recorder = self.record()
        first = recorder.live = MagicMock()
        self.app.switch_live_words()
        first.cancel.assert_called_once()
        self.app.overlay.live.assert_called_with("")
        self.assertEqual((recorder.live, self.app.settings.live_words, self.app.settings.live_service), (None, "Off", "Google"))
        self.app.live_switch.set(True)
        with patch.object(app, "LiveWords") as started:
            self.app.switch_live_words()
        self.assertIs(recorder.live, started.return_value)
        self.assertEqual((started.call_args.args[0].name, self.app.options["live_words"].get()), ("Google", "Google"))
        self.assertIs(self.app.recorder, recorder)  # The dictation itself goes on.

    def test_the_switch_never_picks_a_service_for_the_user(self):
        self.app.live_switch, self.app.tabs, self.app.advanced_page = Value(True), MagicMock(), "advanced"
        self.app.switch_live_words()
        self.assertEqual((self.app.settings.live_words, self.app.live_switch.get()), ("Off", False))
        self.app.tabs.select.assert_called_with("advanced")


class RetryTests(Harness):
    def test_failed_dictation_is_retried_with_paste_again(self):
        self.record()
        with patch("pipeline.transcribe", side_effect=ProviderError("synthetic outage")):
            self.app.finish()
            self.settle()
        self.assertEqual(self.typed, [])
        self.assertIn("Ctrl+Alt+V tries again", self.notices()[0])
        run = self.app.runlog.put.call_args.args[0]
        self.assertEqual(run.audio, "")  # Default settings never store the recording.
        with patch("pipeline.transcribe", return_value="all of my words") as transcribe, \
                patch("pipeline.cleanup", return_value="All of my words."):
            self.app.paste_again()
            self.settle()
        self.assertIn(SPEECH, transcribe.call_args.args[0])
        self.assertEqual(self.typed, [("All of my words.", HERE)])
        self.assertIsNone(self.app.waiting)

    def test_retry_obeys_the_wrong_window_check(self):
        self.record()
        with patch("pipeline.transcribe", side_effect=ProviderError("synthetic outage")):
            self.app.finish()
            self.settle()
        self.target = ELSEWHERE
        with patch("pipeline.transcribe", return_value="private words"), patch("pipeline.cleanup", return_value="Private words."):
            self.app.paste_again()
            self.settle()
        self.assertEqual(self.typed, [])
        self.assertEqual(self.notices()[-1], ("You switched windows", "Ctrl+Alt+V inserts it here"))
        self.app.paste_again()
        self.assertEqual(self.typed, [("Private words.", ELSEWHERE)])

    def test_newer_text_comes_before_an_older_recording(self):
        self.record()
        with patch("pipeline.transcribe", side_effect=ProviderError("synthetic outage")):
            self.app.finish()
            self.settle()
        self.record()
        with patch("pipeline.transcribe", return_value="newer"), patch("pipeline.cleanup", return_value="Newer."):
            self.app.finish()
            self.settle()
        self.app.paste_again()
        self.assertEqual(self.typed, [("Newer.", HERE)] * 2)
        self.assertIsNotNone(self.app.waiting)  # Still available from the tray.

    def test_kept_recording_expires_and_protected_fields_are_never_kept(self):
        self.record()
        with patch("pipeline.transcribe", side_effect=RuntimeError("synthetic surprise")):
            self.app.finish()
            self.settle()
        self.app.waiting.kept_at -= app.KEEP_SECONDS + 1
        self.app.pump()
        self.assertIsNone(self.app.waiting)
        self.record()
        self.app.session.snapshot = Snapshot(HERE, (1,), password=True)
        self.app.finish()
        self.settle()
        self.assertIsNone(self.app.waiting)

    def test_microphone_that_fails_to_close_loses_nothing(self):
        self.record()
        with patch.object(self.app.microphone, "end", side_effect=app.sd.PortAudioError("synthetic")), \
                patch("pipeline.transcribe", return_value="kept"), patch("pipeline.cleanup", return_value="Kept."):
            self.app.finish()
            self.settle()
        self.assertEqual(self.typed, [("Kept.", HERE)])


class PartialAudioTests(Harness):
    def finish_with(self, capture):
        with patch("pipeline.transcribe", return_value="the first half") as transcribe, \
                patch("pipeline.cleanup", return_value="The first half."):
            self.app.pump()
            if self.app.recorder:
                self.app.finish()
            self.settle()
        self.assertIn(b"".join(capture.chunks), transcribe.call_args.args[0])
        self.assertEqual(self.typed, [("The first half.", HERE)])

    def test_overflow_keeps_the_recording_and_warns(self):
        capture = self.record((SPEECH, SPEECH))
        capture.overflow = True
        self.finish_with(capture)
        self.assertEqual(self.notices(), [("The microphone skipped for a moment", "Check the text for gaps")])
        self.assertIn("gaps", self.app.status.set.call_args_list and self.app.detail.set.call_args.args[0])

    def test_unplugged_microphone_finishes_by_itself_with_what_exists(self):
        capture = self.record()
        capture.heard_at -= 2
        self.finish_with(capture)
        self.assertEqual(self.notices(), [("The microphone disconnected", "Everything before that is here")])

    def test_a_stuck_stream_is_released_without_waiting(self):
        capture, released = self.record(), app.threading.Event()
        stream = capture.stream = self.app.microphone.stream = MagicMock()
        stream.abort.side_effect = lambda: released.wait(5)  # A driver that does not answer
        capture.stalled = self.app.microphone.warm = True
        self.assertEqual(len(capture.stop()), 44 + len(SPEECH))
        self.assertIsNone(self.app.microphone.stream)
        stream.stop.assert_not_called()
        released.set()

    def test_finishing_a_recording_never_closes_a_newer_one(self):
        old = self.record()
        old.stream = self.app.microphone.stream = MagicMock()
        self.app.microphone.running = True
        new = self.record()
        new.stream = old.stream
        self.app.microphone.rest(old)
        self.assertIs(self.app.microphone.capture, new)
        new.stream.abort.assert_not_called()
        self.app.microphone.detach(new)
        self.app.microphone.rest(new)
        new.stream.abort.assert_called_once()


class CancelTests(Harness):
    def bring_back(self):
        self.assertEqual(self.typed, [])
        with patch("pipeline.transcribe", return_value="here again"), patch("pipeline.cleanup", return_value="Here again."):
            self.app.paste_again()
            self.settle()
        self.assertEqual(self.typed, [("Here again.", HERE)])

    def test_cancel_while_recording(self):
        ahead = MagicMock()
        self.record()
        self.app.session.ahead = ahead
        self.app.messages.put(("cancel", None))
        with patch("pipeline.transcribe", side_effect=AssertionError("nothing may be sent")):
            self.settle()
        self.assertIsNone(self.app.recorder)
        ahead.cancel.assert_called_once()
        self.assertEqual(self.notices(), [("Cancelled", "Ctrl+Alt+V brings it back")])
        self.bring_back()

    def test_late_result_of_a_cancelled_dictation_is_ignored(self):
        release = app.threading.Event()
        self.record()
        with patch("pipeline.transcribe", side_effect=lambda *_, **__: release.wait(5) and "late words"), \
                patch("pipeline.cleanup", return_value="Late words."):
            self.app.finish()
            self.app.cancel()
            release.set()
            self.settle()
        self.assertEqual(self.app.last_text, "")
        self.app.runlog.put.assert_not_called()
        self.bring_back()

    def test_cancel_while_waiting_for_the_shortcut_keys(self):
        self.record()
        with patch("pipeline.transcribe", return_value="ready"), patch("pipeline.cleanup", return_value="Ready."), \
                patch.object(app, "modifiers_released", return_value=False):
            self.app.finish()
            self.settle()
            waiting = self.app.root.after.call_args.args
            self.app.cancel()
        waiting[1](*waiting[2:])  # The timer that was already scheduled
        self.assertEqual(self.typed, [])
        self.assertEqual(self.notices()[-1], ("Cancelled", "Ctrl+Alt+V inserts your text"))
        self.app.paste_again()
        self.assertEqual(self.typed, [("Ready.", HERE)])

    def test_escape_follows_the_activity_even_after_an_error(self):
        self.record()
        self.app.poll()
        self.app.hotkey.escape.assert_called_with(True)
        with patch.object(self.app, "result", side_effect=RuntimeError("synthetic")), \
                patch("pipeline.transcribe", return_value="x"), patch("pipeline.cleanup", return_value="X."):
            self.app.finish()
            for thread in app.threading.enumerate():
                if "(process)" in thread.name:
                    thread.join(5)
            with self.assertRaises(RuntimeError):
                self.app.poll()
        self.app.poll()
        self.app.hotkey.escape.assert_called_with(False)


class EscapeKeyTests(unittest.TestCase):
    def test_escape_is_registered_only_while_wanted(self):
        messages = queue.Queue()
        hotkey = windows_input.Hotkey(messages, {})
        try:
            self.assertTrue(hotkey.ready.wait(3))
            for wanted in (True, False):
                hotkey.escape(wanted)
                user32 = windows_input.user32
                for _ in range(20):  # Another program can take the key only when Notype does not hold it.
                    app.time.sleep(.05)
                    free = user32.RegisterHotKey(None, 5, 0x4000, 0x1B)
                    if free:
                        user32.UnregisterHotKey(None, 5)
                    if bool(free) != wanted:
                        break
                self.assertEqual(bool(free), not wanted)
        finally:
            hotkey.close()
        self.assertFalse(hotkey.thread.is_alive())

    @patch("windows_input.user32")
    def test_only_escape_is_withheld(self, user32):
        user32.CallNextHookEx.return_value = 0
        messages = queue.Queue()
        key = windows_input.EscapeKey(messages)

        def send(vk, message):
            event = windows_input.LowLevelKeyboard(vk=vk)
            return key.handle_event(0, message, windows_input.ct.addressof(event))
        self.assertEqual([send(0x41, 0x100), send(0x1B, 0x100), send(0x1B, 0x100), send(0x1B, 0x101), send(0x1B, 0x101)],
                         [0, 1, 1, 1, 0])
        self.assertEqual(messages.qsize(), 1)


FOUND = [(4, "Desk Mic (USB Audio)", "MME"), (7, "Headset", "MME"), (9, "Desk Mic (USB Audio)", "Windows WASAPI")]


class MicrophoneTests(unittest.TestCase):
    def test_names_survive_renumbering_and_old_settings(self):
        self.assertEqual(audio.find("Desk Mic (USB Audio) · Windows WASAPI", FOUND), 9)
        self.assertEqual(audio.find("Desk Mic (3- USB Audio) · Windows WASAPI", FOUND), 9)  # Another USB port
        self.assertEqual(audio.find("2: Headset", FOUND), 7)  # Saved by an older version, renumbered since
        self.assertEqual(audio.find("9: Desk Mic (USB Audio)", FOUND), 9)
        self.assertIsNone(audio.find("Studio Mic · MME", FOUND))
        self.assertEqual(audio.preferred("Default"), [])
        self.assertEqual(audio.preferred("5: Odd\r\nname"), ["5: Odd name"])
        self.assertEqual(audio.preferred("5: Odd name\nHeadset · MME"), ["5: Odd name", "Headset · MME"])

    def open(self, setting, broken=()):
        microphone, opened = Microphone(), []

        def connect(device, _run=True):
            opened.append(device)
            if device in broken:
                raise app.sd.PortAudioError("synthetic")
        with patch.object(microphone, "refresh"), patch.object(microphone, "connect", side_effect=connect), \
                patch.object(audio, "devices", return_value=FOUND), \
                patch.object(audio.sd, "query_devices", side_effect=lambda device, _kind: {"name": f"device {device}"}):
            microphone.setting = setting
            microphone.open()
        return opened, microphone.fallback

    def test_next_choice_then_the_windows_default(self):
        self.assertEqual(self.open("Headset · MME"), ([7], ""))
        self.assertEqual(self.open("Studio Mic · MME\nHeadset · MME"), ([7], "device 7"))
        self.assertEqual(self.open("Headset · MME\nStudio Mic · MME", broken=(7,)), ([7, None], "device None"))
        self.assertEqual(self.open("Default"), ([None], ""))

    def test_plugging_something_in_refreshes_the_list(self):
        microphone = Microphone()
        with patch.object(audio, "connected", return_value=("New Mic",)), patch.object(audio.sd, "_terminate") as end, \
                patch.object(audio.sd, "_initialize") as begin:
            microphone.refresh()
            microphone.refresh()
        self.assertEqual((end.call_count, begin.call_count), (1, 1))

    def heard(self, *moments):
        """Feed (loudness, seconds) pairs in 20 ms packets; return the times at which the warning was showing."""
        microphone, noise, warned = Microphone(), random.Random(7), []
        capture = microphone.capture = Capture(microphone, 16000, 10_000_000)
        for level, seconds in moments:
            for _ in range(round(seconds / .02)):
                packet = array("h", (round(noise.gauss(0, level)) for _ in range(320))).tobytes()
                microphone.receive(packet, 320, None, SimpleNamespace(input_overflow=False))
                if capture.silent():
                    warned.append(capture.seconds())
        return warned

    def test_silent_microphone_warns_within_three_seconds(self):
        for level in (0, 20, 120):  # Muted, a quiet room and a noisy room
            self.assertLess(self.heard((level, 4))[0], 3, level)
        warned = self.heard((0, 4), (900, 1))
        self.assertLess(warned[-1], 4.3)  # Speech clears it.

    def test_speech_and_later_pauses_never_warn(self):
        self.assertEqual(self.heard((30, 1), (180, .4), (40, .2), (200, .4), (0, 6)), [])  # Quiet speech, then a long pause
        self.assertEqual(self.heard((900, 5)), [])

    def test_twenty_minutes_with_a_warning_before_the_end(self):
        microphone = Microphone()
        microphone.stream, microphone.rate, microphone.heard_at = MagicMock(), 16000, app.time.monotonic()
        microphone.setting = "Default"
        capture = microphone.start("Default", Settings().max_minutes)
        capture.heard, minute, status = True, bytes(60 * 32000), SimpleNamespace(input_overflow=False)
        notes = []
        for _ in range(21):
            microphone.receive(minute, 0, None, status)
            notes.append(app.Notype.recording_note(capture))
        self.assertEqual([index + 1 for index, note in enumerate(notes) if note], [19, 20, 21])
        self.assertEqual((capture.seconds(), capture.limited), (1200, True))  # Memory stays bounded.
        self.assertEqual(capture.problem()[1], "Everything before that is here")

    def test_the_overlay_names_the_microphone_and_the_problem(self):
        capture = Capture(None, 16000, 10_000_000)
        capture.fallback = "Headset"
        self.assertEqual(app.Notype.recording_note(capture), "Using Headset")
        capture.bytes_recorded = 3 * 32000
        self.assertEqual(app.Notype.recording_note(capture), "We can't hear you")
        capture.heard = True
        capture.bytes_recorded = 5 * 32000
        self.assertEqual(app.Notype.recording_note(capture), "")

    def test_the_overlay_shows_the_latest_words_but_a_problem_comes_first(self):
        notype, capture = app.Notype.__new__(app.Notype), Capture(None, 16000, 10_000_000)
        self.assertEqual(notype.caption_for(capture), ("", False))
        notype.heard(capture, "Please bring the paper lanterns to the hall by Monday")
        self.assertEqual(notype.caption_for(capture), (notype.caption[1], False))
        self.assertTrue(notype.caption[1].startswith("…") and notype.caption[1].endswith("by Monday") and len(notype.caption[1]) < 40)
        self.assertEqual(notype.caption_for(Capture(None, 16000, 10_000_000))[0], "")  # Another recording
        capture.bytes_recorded = 3 * 32000
        self.assertEqual(notype.caption_for(capture), ("We can't hear you", True))

    def stream(self, microphone):
        microphone.stream, microphone.rate, microphone.setting = MagicMock(), 16000, "Default"
        return microphone.stream

    def test_a_ready_microphone_starts_without_opening_and_is_switched_off_again(self):
        microphone = Microphone()
        stream = self.stream(microphone)
        with patch.object(microphone, "open") as opened:
            for count in (1, 2):
                capture = microphone.start("Default")
                self.assertEqual((stream.start.call_count, microphone.running), (count, True))
                microphone.detach(capture)
                microphone.rest(capture)
                self.assertEqual((stream.abort.call_count, microphone.running), (count, False))
            opened.assert_not_called()
        stream.close.assert_not_called()

    def test_a_newer_recording_keeps_the_microphone_on(self):
        microphone = Microphone()
        stream = self.stream(microphone)
        first = microphone.start("Default")
        second = microphone.start("Default")
        microphone.rest(first)
        stream.abort.assert_not_called()
        self.assertIs(microphone.capture, second)

    def test_a_ready_microphone_is_reopened_after_a_change(self):
        def opened(run=True):
            self.stream(microphone)
            microphone.running = run
        for change in ("plugged", "broken", "stalled"):
            with self.subTest(change=change):
                microphone = Microphone()
                stream = self.stream(microphone)
                if change == "broken":
                    stream.start.side_effect = audio.sd.PortAudioError("synthetic")
                with patch.object(microphone, "open", side_effect=opened) as opening, \
                        patch.object(audio, "connected", return_value=("New Mic",) if change == "plugged" else microphone.connected):
                    capture = microphone.start("Default")
                    if change == "stalled":
                        capture.stalled = True
                        microphone.detach(capture)
                        microphone.rest(capture)
                        self.assertIsNone(microphone.stream)
                    else:
                        opening.assert_called_once()

    def test_keeping_ready_never_records(self):
        microphone = Microphone()
        microphone.closed.wait = lambda _seconds: True
        with patch.object(audio, "connected", return_value=("Mic",)), patch.object(microphone, "open") as opened:
            microphone.keep_ready()
        opened.assert_called_once_with(run=False)
        self.assertIsNone(microphone.capture)


class SpeedTests(Harness):
    def arm(self):
        self.app.hold_binding = SimpleNamespace(key=0, pressed=lambda: True)
        self.app.shortcuts = {"hold": self.app.hold_binding}
        capture = Capture(self.app.microphone, 16000, 10_000_000)
        with patch.object(self.app.microphone, "start", return_value=capture):
            self.app.request_start("hold", HERE)
        return capture

    def test_the_notch_and_the_microphone_come_with_the_keys(self):
        capture = self.arm()
        self.app.overlay.show.assert_called_once()
        self.assertIs(self.app.armed, capture)
        self.assertIsNone(self.app.recorder)  # Nothing is read or sent until the keys have been held for a moment.

    def test_a_windows_shortcut_drops_the_recording(self):
        capture = self.arm()
        with patch.object(self.app.microphone, "end") as end:
            self.app.cancel_modifier_hold()
        end.assert_called_once_with(capture)
        self.app.overlay.hide.assert_called_once()
        self.assertEqual((self.app.armed, self.app.pending_start, self.app.waiting), (None, None, None))

    def dictate(self):
        self.record()
        with patch("pipeline.transcribe", return_value="some words"), patch("pipeline.cleanup", return_value="Some words."):
            self.app.finish()
            self.settle()

    def test_the_text_and_the_tick_come_before_the_window(self):
        order = []
        self.app.clipboard.paste.side_effect = lambda *_: order.append("text") or True
        self.app.overlay.finish.side_effect = lambda *_: order.append("tick")
        self.app.history_list.fill.side_effect = lambda *_: order.append("window")
        self.dictate()
        self.assertEqual(order, ["text", "tick", "window"])

    def test_text_is_typed_only_where_pasting_is_not_safe(self):
        for program, limit, keeps, typed in (("notepad", 5000, True, 0), ("WindowsTerminal", 5000, True, 0),
                                             ("WindowsTerminal", 5, True, 1), ("alacritty", 5000, True, 1), ("notepad", 5000, False, 1)):
            with self.subTest(program=program, limit=limit, keeps=keeps), patch.object(app, "TERMINAL_PASTE", limit), \
                    patch.object(app, "window_metadata", return_value=(program, "x")):
                app.type_text.reset_mock()
                self.typed.clear()
                self.app.clipboard.paste.side_effect = lambda text, target, *_: keeps and not self.typed.append((text, target))
                self.dictate()
                self.assertEqual((app.type_text.call_count, self.typed), (typed, [("Some words.", HERE)]))


class RewriteTests(Harness):
    def rewrite(self, answer, selected="um the the plan", **window):
        with patch.object(app, "capture", return_value=Snapshot(HERE, (1,), selected=selected)), \
                patch.object(app, "window_metadata", return_value=("notepad", "x")) if not window else patch.object(
                    app, "window_metadata", return_value=(window["app"], "x")), \
                patch("pipeline.cleanup", side_effect=[answer] * 2) as cleanup, patch.object(app, "Changes") as changes:
            self.app.rewrite(0, HERE)
            self.settle()
        return cleanup, changes

    def test_the_selection_is_replaced_and_can_be_undone(self):
        cleanup, changes = self.rewrite("The plan")
        self.assertEqual(cleanup.call_args.kwargs["selection"], "um the the plan")
        self.assertEqual(self.typed, [("The plan", HERE)])
        self.assertEqual(changes.call_args.args[1:4], ("Tighten", "um the the plan", "The plan"))
        self.assertEqual((self.app.inserted.other, self.app.processing), ("um the the plan", False))

    def test_a_failed_or_empty_rewrite_leaves_the_selection_alone(self):
        for answer in (ProviderError("synthetic outage"), "", "um the the plan"):
            _, changes = self.rewrite(answer)
            changes.assert_not_called()
        self.assertEqual((self.typed, self.app.processing), ([], False))
        self.assertEqual(self.notices()[-1][0], "Your text is unchanged")

    def test_nothing_is_sent_without_a_selection_or_in_a_terminal(self):
        for cleanup, _ in (self.rewrite("x", selected=""), self.rewrite("x", app="WindowsTerminal")):
            cleanup.assert_not_called()
        self.assertFalse(self.app.processing)

    def test_esc_stops_a_rewrite(self):
        with patch.object(app, "capture", return_value=Snapshot(HERE, (1,), selected="old")), \
                patch("pipeline.cleanup", return_value="new"):
            self.app.rewrite(0, HERE)
            self.app.cancel()
            self.settle()
        self.assertEqual(self.typed, [])


class UndoTests(Harness):
    def setUp(self):
        super().setUp()
        self.field, self.selected = "", []
        for patcher in (patch.object(app, "native_field", return_value=None),
                        patch.object(app, "select_text", side_effect=self.select)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def select(self, target, text):
        self.selected.append(text)
        return self.field == text

    def dictate(self):
        self.record()
        with patch("pipeline.transcribe", return_value="um send it on friday"), \
                patch("pipeline.cleanup", return_value="Send it on Friday."):
            self.app.finish()
            self.settle()
        self.field = self.typed[-1][0]

    def test_undo_swaps_to_the_spoken_words_and_back(self):
        self.dictate()
        for expected in ("um send it on friday", "Send it on Friday.", "um send it on friday"):
            self.app.undo_cleanup()
            self.assertEqual(self.typed[-1], (expected, HERE))
            self.field = expected

    def test_changed_text_is_never_touched_and_the_original_is_copied(self):
        self.dictate()
        self.field = "Send it on Friday. And more"
        self.app.undo_cleanup()
        self.assertEqual(len(self.typed), 1)
        self.app.root.clipboard_append.assert_called_with("um send it on friday")
        self.assertIn("Copied", self.notices()[-1][1])

    def test_undo_in_another_window_or_a_terminal_only_copies(self):
        self.dictate()
        self.target = ELSEWHERE
        self.app.undo_cleanup()
        self.target = HERE
        with patch.object(app, "window_metadata", return_value=("WindowsTerminal", "Synthetic")):
            self.app.undo_cleanup()
        self.assertEqual((len(self.typed), self.selected), (1, []))

    def test_times_for_the_comparison_hold_no_words(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "times.txt"
            self.dictate()
            self.assertFalse(path.exists())
            with patch.dict("os.environ", {"NOTYPE_BENCH_TIMES": str(path)}):
                self.dictate()
            self.assertRegex(path.read_text(), r"^\d+\.\d{3}\n$")

    def test_nothing_to_undo(self):
        self.app.undo_cleanup()
        self.assertEqual(self.notices()[-1][0], "Nothing to undo")


if __name__ == "__main__":
    unittest.main()

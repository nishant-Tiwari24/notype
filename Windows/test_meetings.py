"""Notes from calls and conversations. Invented talk, made-up sound, simulated services."""

from array import array
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import meetings
from meetings import Line, NoteTaker, OTHERS, Part, RATE, Track, YOU, ask_text, read_notes, said_at, speech_services, transcribe_part, transcript, without_echo
from notes import NoteStore
from overflow import services
from pipeline import COOLDOWNS
import provider
from provider import ProviderError
from settings import Settings

SETTINGS = Settings(fallback_model="")
TALK = "Wren will order the lanterns before Friday and Odalys books the hall for the open evening. " * 3
ANSWER = """TITLE: Planning the open evening
SUMMARY: Wren and Odalys split the work.
KEY POINTS:
- The evening needs lanterns.
DECISIONS:
TO DO:
- Wren: order the lanterns by Friday
OPEN QUESTIONS:
- **Who** brings the tea?"""


def sound(seconds, level=6000):
    return array("h", [level, -level] * int(RATE * seconds / 2)).tobytes()


def said(text):
    return {"choices": [{"message": {"content": text}}]}


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


class TrackTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.track = Track(YOU, self.clock)

    def play(self, *stretches):
        for seconds, level in stretches:
            for _ in range(round(seconds * 10)):
                self.clock.now += .1
                self.track.feed(sound(.1, level))

    def test_silence_is_never_sent_and_times_are_kept(self):
        self.play((5, 0), (4, 6000), (30, 0), (3, 6000), (2, 0))
        part = self.track.take(everything=True)
        self.assertLess(len(part.pcm) / 2 / RATE, 9)
        self.assertAlmostEqual(said_at(part.marks, .5), 5.2, delta=.4)
        self.assertAlmostEqual(said_at(part.marks, part.marks[1][0] + 1), 39.7, delta=.5)
        self.assertIsNone(self.track.take(everything=True))

    def test_parts_wait_until_there_is_enough_but_not_forever(self):
        self.play((12, 6000), (2, 0))
        self.assertIsNone(self.track.take())
        self.play((150, 0))
        self.assertIsNotNone(self.track.take())

    def test_a_long_talk_without_pauses_is_split_and_clicks_are_ignored(self):
        self.play((90, 6000))
        self.assertAlmostEqual(len(self.track.take().pcm) / 2 / RATE, 84, delta=3)
        clicks = Track(YOU, self.clock)
        clicks.feed(sound(.1) + sound(2, 0))
        self.assertIsNone(clicks.take(everything=True))

    def test_a_gap_in_the_stream_keeps_the_clock_right(self):
        self.play((2, 6000))
        self.clock.now += 60  # The PC played nothing, so nothing arrived.
        self.play((2, 6000), (1, 0))
        part = self.track.take(everything=True)
        self.assertAlmostEqual(part.marks[1][1], 62, delta=.3)


class TranscriptTests(unittest.TestCase):
    def setUp(self):
        for store in (COOLDOWNS, provider.LEFT):
            store.clear()
            self.addCleanup(store.clear)

    def test_segments_get_their_place_in_the_meeting(self):
        part = Part(OTHERS, sound(1), [(0.0, 10.0), (5.0, 100.0)])
        answer = {"text": "First thing. Second thing.", "segments": [
            {"start": 1, "end": 3, "text": " First thing."}, {"start": 5.5, "end": 7, "text": " Second thing."}, {"start": "x"}]}
        with patch("provider.request_json", return_value=answer):
            lines = transcribe_part(part, SETTINGS, [("https://speech.example/v1", "whisper-x", "key")])
        self.assertEqual([(line.at, line.text) for line in lines], [(11.0, "First thing."), (100.5, "Second thing.")])

    def test_sentences_run_together_are_pulled_apart(self):
        marks = [(0.0, 10.0), (5.0, 100.0)]
        self.assertEqual([int(at) for _, at, _ in meetings.spread(marks, 0, 10, "The oven arrives soon. The menu is done.")], [10, 100])
        self.assertEqual(meetings.spread(marks, 5, 10, "One. Two."), [("One. Two.", 100.0, 104.9)])
        late = [(0.0, 28.0), (9.3, 51.0)]  # A short answer long after the question it was joined to
        self.assertEqual([round(at) for _, at, _ in meetings.spread(late, 0, 9.8, "Do we have a permit for the tables outside? Agreed.")], [28, 51])

    def test_meetings_leave_the_dictation_allowance_alone_and_never_go_to_google(self):
        found = speech_services(SETTINGS, "main", "", services("0" * 32, "cloud", "google"))
        self.assertIn("cloudflare", found[0][0])
        self.assertFalse([url for url, _, _ in found if "google" in url])

    def test_the_users_own_voice_is_not_written_twice(self):
        lines = [Line(10, OTHERS, "The lanterns arrive on Friday morning", 13), Line(10.5, YOU, "the lanterns arrive on friday morning", 13),
                 Line(14, YOU, "Great, I will unpack them", 16), Line(200, YOU, "The lanterns arrive on Friday morning", 203)]
        self.assertEqual([line.at for line in without_echo(lines)], [10, 14, 200])

    def test_turns_are_joined_and_timed(self):
        lines = [Line(3, YOU, "Hello.", 4), Line(5, YOU, "Shall we start?", 6), Line(7, OTHERS, "Yes.", 8), Line(3700, YOU, "Bye.", 3701)]
        self.assertEqual(transcript(lines), "[0:03] You: Hello. Shall we start?\n[0:07] Others: Yes.\n[1:01:40] You: Bye.")

    def test_notes_are_read_from_the_answer(self):
        title, text = read_notes(ANSWER)
        self.assertEqual(title, "Planning the open evening")
        self.assertIn("To do\n- Wren: order the lanterns by Friday", text)
        self.assertNotIn("SUMMARY", text)
        self.assertNotIn("**", text)
        self.assertEqual(read_notes("TITLE: Tea\nSUMMARY: Short.\nDECISIONS:\n- Buy tea\nOPEN QUESTIONS:\n- None.")[1], "Short.\n\nDecisions\n- Buy tea")
        self.assertEqual(read_notes("Just some words."), ("", "Just some words."))
        self.assertEqual(read_notes("TITLE: Tea\nSUMMARY: Short.\nDECISIONS:\n\nTO DO:\n- You: buy tea"), ("Tea", "Short.\n\nTo do\n- You: buy tea"))

    def test_a_short_limit_is_waited_out(self):
        waits = []
        def wait(seconds):
            waits.append(seconds)
            COOLDOWNS.clear()
        with patch("provider.request_json", side_effect=[ProviderError("busy", 429, retry_after=5), said("Done.")]):
            self.assertEqual(ask_text("rules", "words", SETTINGS, "key", (), wait), "Done.")
        self.assertEqual(len(waits), 1)


class NoteTakerTests(unittest.TestCase):
    def setUp(self):
        for store in (COOLDOWNS, provider.LEFT):
            store.clear()
            self.addCleanup(store.clear)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = NoteStore(Path(folder.name) / "Notes")
        self.track = Track(OTHERS)
        self.track.ready = [(2.0, sound(3))]

    def taker(self, note=None):
        return NoteTaker(note or self.store.new(source="Zoom"), [self.track], self.store, SETTINGS, ("key", "key", "", ()))

    def serve(self, speech=None):
        def request(path, *_args, **_options):
            if path == "/audio/transcriptions":
                if speech:
                    raise speech
                return {"text": TALK}
            return said(ANSWER)
        return patch("provider.request_json", side_effect=request)

    def test_one_microphone_for_everybody_never_guesses_who_you_are(self):
        for speaker, expected in ((OTHERS, False), ("", True)):
            self.track = Track(speaker)
            self.track.ready = [(2.0, sound(3))]
            taker = self.taker()
            with self.serve() as asked:
                taker.start()
                taker.finish()
                taker.thread.join(10)
            rules = [str(call.args[2]) for call in asked.call_args_list if call.args[0] == "/chat/completions"]
            self.assertEqual(["does not mark who spoke" in rule for rule in rules], [expected])

    def test_a_meeting_becomes_notes(self):
        taker = self.taker()
        with self.serve():
            taker.start()
            taker.finish()
            taker.thread.join(10)
        note, = self.store.load()
        self.assertEqual((note.state, note.title, note.source), ("ready", "Planning the open evening", "Zoom"))
        self.assertEqual(note.lines[0].speaker, OTHERS)
        self.assertFalse(list(self.store.sounds(note.id)))

    def test_nothing_is_lost_without_a_connection(self):
        taker = self.taker()
        with self.serve(ProviderError("synthetic outage", 503)):
            taker.start()
            taker.finish()
            taker.thread.join(10)
        note, = self.store.load()
        self.assertEqual(note.state, "waiting")
        self.assertEqual(len(list(self.store.sounds(note.id))), 1)
        COOLDOWNS.clear()
        self.track.ready = []
        with self.serve():
            self.taker(note).complete()
        self.assertEqual(self.store.load()[0].state, "ready")
        self.assertFalse(list(self.store.sounds(note.id)))

    def test_long_meetings_are_summed_up_in_parts(self):
        note = self.store.new()
        note.lines = [Line(at * 10, YOU, "word " * 40, at * 10 + 9) for at in range(200)]
        note.lines.append(Line(2005, OTHERS, "the very last remark", 2006))
        self.track.ready = []
        asked = []
        def request(_path, _key, body, *_args, **_options):
            rules, words = (message["content"] for message in json.loads(body)["messages"])
            asked.append(words)
            return said("- a point" if rules == meetings.CONDENSE_PROMPT else ANSWER)
        with patch("provider.request_json", side_effect=request):
            self.taker(note).complete()
        self.assertEqual(note.state, "ready")
        self.assertGreater(len(asked), 3)
        self.assertTrue(all(len(words.split()) < 3200 for words in asked))
        self.assertIn("a point", asked[-1])
        self.assertIn("the very last remark", asked[-1])

    def test_abandoned_notes_write_nothing(self):
        taker = self.taker()
        with self.serve() as ask:
            taker.start()
            taker.abandon()
            taker.thread.join(5)
        ask.assert_not_called()
        self.assertEqual(self.store.load(), [])


class NoteStoreTests(unittest.TestCase):
    def test_notes_are_encrypted_and_deleting_removes_everything(self):
        with tempfile.TemporaryDirectory() as folder:
            store = NoteStore(folder)
            note = store.new(title="Invented plan")
            note.lines = [Line(1, YOU, "An invented remark", 2)]
            store.save(note)
            store.keep_sound(note.id, Part(YOU, b"\1\2" * 10, [(0.0, 4.0)]))
            for path in Path(folder).iterdir():
                self.assertNotIn(b"nvented", path.read_bytes())
            self.assertEqual(store.load()[0], note)
            (_, part), = store.sounds(note.id)
            self.assertEqual((part.speaker, part.pcm, part.marks), (YOU, b"\1\2" * 10, [(0.0, 4.0)]))
            (Path(folder) / "broken.note").write_bytes(b"not a note")
            self.assertEqual(len(store.load()), 1)
            store.delete(note.id)
            self.assertEqual([path.name for path in Path(folder).iterdir()], ["broken.note"])


if __name__ == "__main__":
    unittest.main()

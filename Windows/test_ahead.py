"""Synthetic tones and silence exercise background transcription."""

from array import array
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from ahead import AheadTranscriber, split
from pipeline import speech_to_text
from provider import ProviderError, wav_bytes
from settings import Settings

LOUD, SOFT, QUIET = (array("h", [level, -level] * 800).tobytes() for level in (6000, 300, 0))  # .1 s at 16 kHz


class AheadTests(unittest.TestCase):
    def ahead(self, chunks, transcribe):
        recorder = SimpleNamespace(chunks=chunks, rate=16000, microphone=SimpleNamespace(capture=None))
        with patch.object(threading.Thread, "start"), patch.object(threading.Thread, "join"):
            ahead = AheadTranscriber(recorder, transcribe)
            for _ in range(4):
                ahead.step()
            return ahead.finish()

    def test_segments_cover_all_audio_once(self):
        sent = []

        def transcribe(audio, previous):
            sent.append((audio[44:], previous))
            return f"part {len(sent)}"
        chunks = [LOUD] * 160 + [QUIET] * 8 + [LOUD] * 40
        self.assertEqual(self.ahead(chunks, transcribe), "part 1 part 2")
        self.assertEqual(b"".join(audio for audio, _ in sent), b"".join(chunks))
        self.assertEqual([previous for _, previous in sent], ["", "part 1"])

    def test_someone_who_hardly_pauses_is_still_cut_while_talking(self):
        recorder = SimpleNamespace(chunks=([LOUD] * 40 + [QUIET] * 4) * 7, rate=16000, microphone=SimpleNamespace(capture=None))
        heard = []
        with patch.object(threading.Thread, "start"):
            ahead = AheadTranscriber(recorder, lambda *_: "words", heard.append)
            ahead.step()
        self.assertEqual(heard, ["words"])
        self.assertLess(ahead.seconds(0, ahead.cut), 27)

    def test_quiet_last_words_are_sent(self):
        sent = []
        self.ahead([LOUD] * 160 + [QUIET] * 8 + [SOFT] * 20, lambda audio, _: sent.append(audio) or "x")
        self.assertEqual(len(sent), 2)

    def test_short_or_failed_recordings_are_sent_whole(self):
        self.assertIsNone(self.ahead([LOUD] * 50 + [QUIET] * 8, lambda *_: self.fail()))

        def failing(*_):
            raise ProviderError("synthetic")
        self.assertIsNone(self.ahead([LOUD] * 160 + [QUIET] * 8, failing))

    def test_a_long_recording_is_split_at_pauses_and_nothing_is_missing(self):
        speech = ([LOUD] * 45 + [QUIET] * 8) * 6  # 32 seconds, just over 1 MB
        sent = []
        with patch("pipeline.transcribe", side_effect=lambda audio, *_args, **_options: sent.append(audio) or f"part {len(sent)}"):
            text = speech_to_text(wav_bytes(b"".join(speech), 16000), Settings(max_audio_mb=1), "key")
        self.assertEqual(text, "part 1 part 2")
        self.assertTrue(all(len(audio) <= 1_000_000 for audio in sent))
        self.assertEqual(b"".join(audio[44:] for audio in sent), b"".join(speech))
        self.assertEqual(sent[0][-3200:], QUIET)  # Cut inside a pause

    def test_speech_without_pauses_is_still_split(self):
        parts = split(wav_bytes(LOUD * 10, 16000), 12_000)
        self.assertLessEqual(max(map(len, parts)), 12_000)
        self.assertEqual(b"".join(part[44:] for part in parts), LOUD * 10)


if __name__ == "__main__":
    unittest.main()

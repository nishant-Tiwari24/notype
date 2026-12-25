"""Transcribe long dictations in the background, at pauses, so only the last part is left when recording stops."""

from array import array
import io
import math
import threading
import wave

from provider import ProviderError, wav_bytes

SEGMENT_SECONDS = 15  # Shorter dictations are sent whole, which keeps the full context for the speech model.
PAUSE_SECONDS = .6
HURRY_SECONDS = 22  # Someone who hardly pauses is cut at a shorter gap from here on.
SHORT_PAUSE = .3
QUIET = 60  # Loudness below this is never speech.


def loudness(pcm):
    samples = array("h", pcm)[::4]
    return math.sqrt(sum(sample * sample for sample in samples) / len(samples)) if samples else 0.0


def split(audio, limit):
    """Cut a WAV into uploads of at most limit bytes, each ending at the quietest moment of its last quarter."""
    with wave.open(io.BytesIO(audio)) as source:
        rate, pcm = source.getframerate(), source.readframes(source.getnframes())
    size, step = limit - 44 - limit % 2, rate // 10 * 2  # Tenths of a second
    parts, start = [], 0
    while len(pcm) - start > size:
        first = start + size * 3 // 4 // 2 * 2
        levels = [loudness(pcm[at:at + step]) for at in range(first, start + size - step, step)] or [0]
        window = max(1, round(PAUSE_SECONDS * 10))
        quietest = min(range(max(1, len(levels) - window + 1)), key=lambda index: sum(levels[index:index + window]))
        end = first + (quietest * step + min(window, len(levels)) * step // 2) // 2 * 2
        parts.append(wav_bytes(pcm[start:end], rate))
        start = end
    return [*parts, wav_bytes(pcm[start:], rate)]


class AheadTranscriber:
    def __init__(self, recorder, transcribe, heard=lambda text: None):
        """transcribe(wav, previous_text) returns text or raises ProviderError. heard(text) gets each part while recording goes on."""
        self.recorder, self.transcribe, self.heard = recorder, transcribe, heard
        self.parts, self.failed = [], False
        self.index = self.cut = 0  # Chunks inspected, and the first chunk not yet transcribed.
        self.quiet_from = None
        self.loudest = 0.0
        self.spoken = False
        self.stopped = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        while not self.failed and not self.stopped.wait(.15):
            if self.recorder.microphone.capture is not self.recorder:
                return  # Finished or cancelled: never start another request.
            self.step()

    def cancel(self):
        """Send nothing more. A request already on its way cannot be recalled."""
        self.failed = True
        self.stopped.set()

    def seconds(self, first, last):
        return sum(map(len, self.recorder.chunks[first:last])) / 2 / self.recorder.rate

    def inspect(self):
        """Look at the next chunk and track the current pause."""
        level = loudness(self.recorder.chunks[self.index])
        self.loudest = max(level, self.loudest * .9995)
        if level < max(QUIET, self.loudest * .12):
            if self.quiet_from is None:
                self.quiet_from = self.index
        else:
            self.quiet_from, self.spoken = None, True
        self.index += 1

    def step(self):
        while self.index < len(self.recorder.chunks):
            self.inspect()
            if not self.spoken or self.quiet_from is None:
                continue
            length = self.seconds(self.cut, self.index)
            pause = SHORT_PAUSE if length >= HURRY_SECONDS else PAUSE_SECONDS
            if length >= SEGMENT_SECONDS and self.seconds(self.quiet_from, self.index) >= pause:
                self.send((self.quiet_from + self.index) // 2)
                if not self.failed and self.parts[-1]:
                    self.heard(self.parts[-1])
                return

    def send(self, end):
        audio = wav_bytes(b"".join(self.recorder.chunks[self.cut:end]), self.recorder.rate)
        try:
            self.parts.append(self.transcribe(audio, " ".join(self.parts)[-200:]))
        except ProviderError:
            self.failed = True
        self.cut, self.spoken = end, False

    def finish(self):
        """Return the complete transcript, or None when the whole recording should be sent instead."""
        self.stopped.set()
        self.thread.join()
        if self.failed or not self.parts:
            return None
        while self.index < len(self.recorder.chunks):
            self.inspect()
        if self.spoken or self.seconds(self.cut, self.index) > 1:  # Quiet last words must not be lost.
            self.send(len(self.recorder.chunks))
        return None if self.failed else " ".join(part for part in self.parts if part)

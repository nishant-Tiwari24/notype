"""Microphone capture, a microphone kept ready but switched off, recording level, and optional audio mute."""

from array import array
import ctypes as ct
from ctypes import wintypes as wt
import io
import math
import re
import threading
import time
import winsound
import wave

import sounddevice as sd

from ahead import QUIET, loudness
from provider import wav_bytes


SILENCE_SECONDS = 2.8  # The warning is on screen within three seconds.
CLEAR_SPEECH = 250  # Loudness no steady room noise is expected to reach.
STALL_SECONDS = 1.5
START_SECONDS = 5


SEPARATOR = " · "  # Between a microphone's name and its Windows audio system


class WaveInCaps(ct.Structure):
    _fields_ = [("manufacturer", wt.WORD), ("product", wt.WORD), ("version", wt.UINT), ("name", wt.WCHAR * 32),
                ("formats", wt.DWORD), ("channels", wt.WORD), ("reserved", wt.WORD)]


def connected():
    """The microphones Windows has right now, the default first. PortAudio's own list never changes by itself."""
    winmm, caps = ct.WinDLL("winmm"), WaveInCaps()
    winmm.waveInGetDevCapsW.argtypes = [ct.c_size_t, ct.POINTER(WaveInCaps), wt.UINT]
    return tuple(caps.name for index in range(winmm.waveInGetNumDevs())
                 if not winmm.waveInGetDevCapsW(index, ct.byref(caps), ct.sizeof(caps)))


def devices():
    """Each input as (number, name, audio system). Numbers change whenever something is plugged in."""
    systems = [system["name"] for system in sd.query_hostapis()]
    return [(index, " ".join(device["name"].split()), systems[device["hostapi"]])
            for index, device in enumerate(sd.query_devices()) if device["max_input_channels"] > 0]


def preferred(setting):
    """The microphones to try, in order. Older versions saved a single "number: name"."""
    if SEPARATOR not in setting:
        setting = " ".join(setting.split())  # Some of those names contained line breaks.
    return [label for label in map(str.strip, setting.splitlines()) if label and label != "Default"]


def find(label, available):
    """The number this microphone has now, or None when it is not connected."""
    old = re.match(r"(\d+): ", label)
    name, _, system = (label[old.end():], "", "") if old else label.rpartition(SEPARATOR) if SEPARATOR in label else (label, "", "")

    def plain(text):  # Windows renames "Mic (USB)" to "Mic (2- USB)" when it moves to another port.
        return re.sub(r"\((\d+)- ", "(", text).casefold()
    for same in (lambda index, other, api: old and index == int(old[1]) and other == name,
                 lambda _, other, api: other == name and api == system,
                 lambda _, other, api: plain(other) == plain(name) and api == system,
                 lambda _, other, api: plain(other) == plain(name)):
        for device in available:
            if same(*device):
                return device[0]
    return None


class Capture:
    def __init__(self, microphone, rate, limit_bytes):
        self.microphone = microphone
        self.rate = rate
        self.chunks = []
        self.overflow = False
        self.level = 0.0
        self.started = time.monotonic()
        self.realtime = None
        self.limit_bytes = limit_bytes
        self.bytes_recorded = 0
        self.limited = False
        self.stream = None
        self.stalled = False
        self.heard = False
        self.floor, self.loud = math.inf, 0
        self.fallback = ""  # The name of the microphone in use, when it is not the first choice.
        self.heard_at = self.started  # When the microphone last delivered anything, even silence.

    def seconds(self):
        return self.bytes_recorded / 2 / self.rate

    def listen(self, level, size):
        """Notice the first speech: clearly loud, or well above the quietest moment. Steady room noise is neither."""
        if self.seconds() < .3:
            return  # Streams open with silence, and shortcut keys click.
        self.floor = min(self.floor, level)
        if level >= min(CLEAR_SPEECH, max(QUIET, self.floor * 3)):
            self.loud += size
            self.heard = self.loud >= .15 * 2 * self.rate

    def ending(self):
        """True during the last minute before a long recording reaches its limit."""
        limit = self.limit_bytes / 2 / self.rate
        return limit > 120 and self.seconds() >= limit - 60

    def silent(self):
        """True while nothing has been heard since the start. Later pauses never count."""
        return not self.heard and self.seconds() >= SILENCE_SECONDS

    def unresponsive(self):
        """True when an unplugged or stuck microphone has stopped delivering audio. Some need a while to begin."""
        return not self.limited and time.monotonic() - self.heard_at > (STALL_SECONDS if self.chunks else START_SECONDS)

    def problem(self):
        """What the user should know about a recording that has gaps or ended early, as a title and a line of text."""
        if self.stalled:
            return "The microphone disconnected", "Everything before that is here"
        if self.limited:
            return "The recording reached its limit", "Everything before that is here"
        return ("The microphone skipped for a moment", "Check the text for gaps") if self.overflow else None

    def stop(self):
        """Release the microphone and return what was recorded, even when the device fails to close."""
        try:
            self.microphone.end(self)
        except (sd.PortAudioError, OSError):
            pass
        return wav_bytes(b"".join(self.chunks), self.rate)


class Microphone:
    def __init__(self):
        self.lock = threading.Lock()
        self.gate = threading.RLock()  # One thread at a time opens, starts, stops or closes the stream.
        self.stream = None
        self.running = False  # An open stream that is not running records nothing, and Windows counts it as unused.
        self.closed = threading.Event()
        self.capture = None
        self.heard_at = 0.0
        self.setting = "Default"
        self.fallback = ""
        self.warm = False
        self.rate = 0
        self.connected = connected()

    def configure(self, setting, warm):
        with self.gate:
            if self.stream and (setting != self.setting or not warm):
                self.close()
            self.setting = setting
            self.warm = warm
            if warm and not self.stream:
                self.open()

    def keep_ready(self):
        """Have the microphone open but switched off, because opening one takes most of a second. Runs on its own thread."""
        failed, before = None, time.time()
        while True:
            now, found = time.time(), connected()
            slept, before = now - before > 15, now  # Streams rarely survive the PC's sleep.
            with self.gate:
                if not self.warm and self.capture is None and not self.running and not self.closed.is_set():
                    if self.stream and (slept or found != self.connected):
                        self.close()
                    if not self.stream and found and found != failed:
                        try:
                            self.open(run=False)
                            if self.fallback:
                                self.close()  # The first choice may be free again by the next recording.
                                failed = found
                        except (sd.PortAudioError, ValueError, OSError):
                            failed = found  # Try again once something is plugged in or removed.
            if self.closed.wait(2):
                return

    def refresh(self):
        """Let PortAudio see what was plugged in or removed. That takes a moment, so only when something was."""
        now = connected()
        if now != self.connected and self.stream and not self.running:
            self.close()
        if now != self.connected and not self.stream and not AudioPlayer.playing:
            sd._terminate()
            sd._initialize()
            self.connected = now

    def labels(self):
        with self.gate:
            self.refresh()
        return [f"{name}{SEPARATOR}{system}" for _, name, system in devices()]

    def open(self, run=True):
        """Open the first preferred microphone that works, or else the Windows default."""
        self.refresh()
        available = devices()
        wanted = [find(label, available) for label in preferred(self.setting)]
        for position, device in enumerate((*wanted, None)):
            if device is None and position < len(wanted):
                continue
            try:
                self.connect(device, run)
            except sd.PortAudioError:
                if position == len(wanted):
                    raise
                continue
            self.fallback = " ".join(sd.query_devices(device, "input")["name"].split()) if position else ""
            return

    def connect(self, device, run=True):
        native_rate = int(sd.query_devices(device=device, kind="input")["default_samplerate"])
        self.rate = native_rate
        try:
            sd.check_input_settings(device=device, samplerate=16000, channels=1, dtype="int16")
            self.rate = 16000  # Speech-sized WAVs allow much longer dictations when the device supports this rate.
        except sd.PortAudioError:
            pass
        for rate in dict.fromkeys((self.rate, native_rate)):
            try:
                stream = sd.RawInputStream(device=device, samplerate=rate, channels=1,
                                          dtype="int16", callback=self.receive)
                try:
                    if run:
                        stream.start()
                except Exception:
                    stream.close()
                    raise
                self.rate, self.running = rate, run
                self.heard_at = time.monotonic()
                self.stream = stream
                return
            except sd.PortAudioError:
                if rate == native_rate:
                    raise

    def start(self, setting, minutes=1):
        with self.gate:
            dead = self.running and time.monotonic() - self.heard_at > STALL_SECONDS  # A warm microphone may have been unplugged since.
            if self.stream and (setting != self.setting or dead or not self.running and connected() != self.connected):
                self.close(dead)
            self.setting = setting
            if self.stream and not self.running:
                try:
                    self.stream.start()
                    self.running, self.heard_at = True, time.monotonic()
                except sd.PortAudioError:
                    self.close(True)
            if not self.stream:
                self.open()
            with self.lock:
                self.capture = Capture(self, self.rate, minutes * 60 * 2 * self.rate)
                self.capture.stream, self.capture.fallback = self.stream, self.fallback
                return self.capture

    def receive(self, data, frames, timestamp, status):
        with self.lock:
            capture = self.capture
            self.heard_at = time.monotonic()
            if capture is None:
                return  # An explicitly warmed microphone never retains idle audio.
            capture.heard_at = self.heard_at
            remaining = capture.limit_bytes - capture.bytes_recorded
            pcm = bytes(data)[:remaining - remaining % 2]
            if not pcm:
                capture.limited = True
                return
            capture.chunks.append(pcm)
            capture.bytes_recorded += len(pcm)
            capture.limited = capture.bytes_recorded >= capture.limit_bytes - 1
            capture.overflow |= bool(status.input_overflow)
            level = loudness(pcm)
            capture.level = min(1.0, level / 8192)
            if not capture.heard:
                capture.listen(level, len(pcm))
            if capture.realtime:
                capture.realtime.append(pcm)

    def attach_realtime(self, capture, session):
        with self.lock:
            if self.capture is capture:
                for chunk in capture.chunks:
                    session.append(chunk)
                capture.realtime = session

    def end(self, capture):
        """Switch the microphone off in the background: that takes a moment, and the text should not wait for it."""
        self.detach(capture)
        threading.Thread(target=self.rest, args=(capture,), daemon=True).start()

    def rest(self, capture):
        """Stop this recording's stream, unless it stays warm or a newer recording already uses it."""
        with self.gate:
            if self.stream is not capture.stream or self.capture:
                return
            # A second choice is not kept, so the next recording looks for the first one again.
            if capture.stalled or capture.fallback:
                self.close(capture.stalled)
            elif not self.warm and self.running:
                self.running = False
                try:
                    self.stream.abort()
                except (sd.PortAudioError, OSError):
                    self.close(True)

    def detach(self, capture):
        with self.lock:
            if self.capture is capture:
                self.capture = None

    def close(self, stuck=False):
        with self.lock:
            capture, self.capture = self.capture, None
            stream, self.stream = self.stream, None
            self.running = False
        if capture and capture.realtime:
            capture.realtime.cancel()
        self.release(stream, stuck)

    @staticmethod
    def release(stream, stuck):
        def abandon():
            try:
                stream.abort()
                stream.close()
            except sd.PortAudioError:
                pass
        if stream and stuck:  # Its driver may never answer, so do not wait for it.
            threading.Thread(target=abandon, daemon=True).start()
        elif stream:
            try:
                stream.stop()
            finally:
                stream.close()


class AudioMute:
    def __init__(self):
        self.endpoint = None

    def begin(self):
        try:
            from pycaw.pycaw import AudioUtilities
            endpoint = AudioUtilities.GetSpeakers().EndpointVolume
            if not endpoint.GetMute():
                endpoint.SetMute(1, None)
                self.endpoint = endpoint
        except Exception:
            return False
        return True

    def end(self):
        if self.endpoint:
            try:
                if self.endpoint.GetMute():
                    self.endpoint.SetMute(0, None)
            except Exception:
                pass
            self.endpoint = None


class AudioPlayer:
    """Local retained-recording playback with pause, seek and progress."""

    playing = 0  # Open players: PortAudio must not be restarted under them.

    def __init__(self, audio, error):
        with wave.open(io.BytesIO(audio), "rb") as source:
            self.rate = source.getframerate()
            self.frames = source.getnframes()
            self.width = source.getsampwidth() * source.getnchannels()
            self.channels = source.getnchannels()
            self.samples = source.readframes(self.frames)
        if self.width != self.channels * 2:
            raise ValueError("Only PCM16 recording playback is supported.")
        self.error = error
        self.position = 0
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.terminated = threading.Event()
        self.paused = False
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def toggle(self):
        with self.lock:
            if self.paused and self.position >= self.frames:
                self.position = 0
        self.paused = not self.paused
        self.wake.set()

    def seek(self, fraction):
        with self.lock:
            self.position = min(self.frames, max(0, int(fraction * self.frames)))
        self.wake.set()

    def progress(self):
        with self.lock:
            return self.position / self.rate, self.frames / self.rate

    def close(self):
        self.terminated.set()
        self.wake.set()

    def run(self):
        AudioPlayer.playing += 1
        try:
            with sd.RawOutputStream(samplerate=self.rate, channels=self.channels, dtype="int16") as stream:
                while not self.terminated.is_set():
                    if self.paused:
                        self.wake.wait(.1)
                        self.wake.clear()
                        continue
                    with self.lock:
                        start = self.position
                        end = min(self.frames, start + max(1, self.rate // 40))
                    if start >= end:
                        self.paused = True
                        self.wake.wait(.1)
                        self.wake.clear()
                        continue
                    stream.write(self.samples[start * self.width:end * self.width])
                    with self.lock:
                        if self.position == start:
                            self.position = end
        except (sd.PortAudioError, OSError):
            self.error()
        finally:
            AudioPlayer.playing -= 1


def alert(volume, ending=False):
    if not volume:
        return
    def play():
        frequency = 600 if ending else 880
        rate = 16000
        count = int(rate * 0.075)
        amplitude = 3800 * volume / 100
        samples = array("h", (int(amplitude * math.sin(2 * math.pi * frequency * i / rate) *
                                  math.sin(math.pi * i / count)) for i in range(count)))
        try:
            winsound.PlaySound(wav_bytes(samples.tobytes(), rate), winsound.SND_MEMORY)
        except RuntimeError:
            pass
    threading.Thread(target=play, daemon=True).start()

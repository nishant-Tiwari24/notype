"""Sound straight from and to Windows: listening for notes, beside any dictation or call, and playing Notype's own short sounds at once."""

import ctypes as ct
from ctypes import HRESULT, POINTER
from ctypes import wintypes as wt
import queue
import threading
import time

import sounds

RATE = 16000
LOOPBACK, CONVERT, QUALITY = 0x00020000, 0x80000000, 0x08000000
SILENT = 2  # The packet holds nothing, whatever its bytes say.


def capture_interface():
    from comtypes import COMMETHOD, GUID, IUnknown

    class IAudioCaptureClient(IUnknown):
        _iid_ = GUID("{C8ADBD64-E71E-48a0-A4DE-185C395CD317}")
        _methods_ = (
            COMMETHOD([], HRESULT, "GetBuffer", (["out"], POINTER(POINTER(ct.c_byte)), "data"), (["out"], POINTER(wt.UINT), "frames"),
                      (["out"], POINTER(wt.DWORD), "flags"), (["out"], POINTER(ct.c_uint64), "position"),
                      (["out"], POINTER(ct.c_uint64), "time")),
            COMMETHOD([], HRESULT, "ReleaseBuffer", (["in"], wt.UINT, "frames")),
            COMMETHOD([], HRESULT, "GetNextPacketSize", (["out"], POINTER(wt.UINT), "frames")))
    return IAudioCaptureClient


def render_interface():
    from comtypes import COMMETHOD, GUID, IUnknown

    class IAudioRenderClient(IUnknown):
        _iid_ = GUID("{F294ACFC-3146-4483-A7BF-ADDCA7C260E2}")
        _methods_ = (
            COMMETHOD([], HRESULT, "GetBuffer", (["in"], wt.UINT, "frames"), (["out"], POINTER(POINTER(ct.c_byte)), "data")),
            COMMETHOD([], HRESULT, "ReleaseBuffer", (["in"], wt.UINT, "frames"), (["in"], wt.DWORD, "flags")))
    return IAudioRenderClient


class Speaker:
    """Plays short sounds, the newest one first. Opening the speakers takes Windows half a second, so they are opened ahead of time
    and only run while something sounds. Stopped, they keep neither the PC awake nor another app waiting."""

    def __init__(self, instead):
        """instead(pcm) plays a sound when this way does not work."""
        self.instead, self.waiting, self.thread, self.client = instead, queue.SimpleQueue(), None, None

    def play(self, pcm):
        """16-bit mono at sounds.RATE, at most a second. Nothing at all only gets the speakers ready."""
        self.waiting.put(pcm)
        if self.thread is None:
            self.thread = threading.Thread(target=self.run, name="Speaker", daemon=True)
            self.thread.start()

    def run(self):
        import comtypes
        comtypes.CoInitialize()
        quiet = None  # When the sound that is playing will be over
        while True:
            try:
                pcm = self.waiting.get(timeout=None if quiet is None else max(0, quiet - time.monotonic()))
            except queue.Empty:
                quiet = None
                try:
                    self.client.Stop()
                except (OSError, comtypes.COMError):
                    self.client = None
                continue
            for _ in range(2):  # The speakers from last time may be unplugged.
                try:
                    self.start(pcm)
                    quiet = time.monotonic() + len(pcm) / 2 / sounds.RATE + .2 if pcm else quiet
                    break
                except (OSError, comtypes.COMError):
                    self.client = quiet = None
            else:
                if pcm:
                    self.instead(pcm)

    def start(self, pcm):
        from comtypes import CLSCTX_ALL, cast
        from pycaw.api.audioclient import IAudioClient, WAVEFORMATEX
        from pycaw.pycaw import AudioUtilities
        device = AudioUtilities.GetDeviceEnumerator().GetDefaultAudioEndpoint(0, 0)
        if self.client is None or device.GetId() != self.opened:
            client = cast(device.Activate(IAudioClient._iid_, CLSCTX_ALL, None), POINTER(IAudioClient))
            sound = WAVEFORMATEX(1, 1, sounds.RATE, sounds.RATE * 2, 2, 16, 0)
            client.Initialize(0, CONVERT | QUALITY, 10_000_000, 0, ct.byref(sound), None)
            interface = render_interface()
            self.buffer = cast(client.GetService(ct.byref(interface._iid_)), POINTER(interface))
            self.client, self.opened = client, device.GetId()
        if pcm:
            self.client.Stop()
            self.client.Reset()
            frames = len(pcm) // 2
            ct.memmove(self.buffer.GetBuffer(frames), pcm, frames * 2)
            self.buffer.ReleaseBuffer(frames, 0)
            self.client.Start()


class Listener:
    """Calls heard(pcm) with 16 kHz mono sound until closed. It follows the default device and survives one being unplugged."""

    def __init__(self, heard, playing=False, wanted=()):
        """playing: listen to what the PC plays instead of a microphone. wanted: preferred microphone names, best first."""
        self.heard, self.playing, self.wanted = heard, playing, [name.casefold() for name in wanted]
        self.closed = threading.Event()
        self.working = threading.Event()
        self.thread = threading.Thread(target=self.run, name="Listener", daemon=True)
        self.thread.start()

    def close(self):
        self.closed.set()
        self.thread.join(3)

    def run(self):
        import comtypes
        comtypes.CoInitialize()  # Importing it may have done so already, in this same way.
        try:
            while not self.closed.is_set():
                try:
                    self.listen()
                except (OSError, comtypes.COMError):
                    self.working.clear()  # Unplugged, or taken over by another app. Look again in a moment.
                self.closed.wait(1)
        finally:
            comtypes.CoUninitialize()

    def device(self):
        from pycaw.pycaw import AudioUtilities
        enumerator = AudioUtilities.GetDeviceEnumerator()
        if self.wanted:
            for number in range((found := enumerator.EnumAudioEndpoints(1, 1)).GetCount()):  # Active microphones
                device = found.Item(number)
                name = (AudioUtilities.CreateDevice(device).FriendlyName or "").casefold()
                if any(name.startswith(wanted) or wanted.startswith(name) for wanted in self.wanted if name):
                    return enumerator, device
        return enumerator, enumerator.GetDefaultAudioEndpoint(0 if self.playing else 1, 0 if self.playing else 2)

    def listen(self):
        from comtypes import CLSCTX_ALL, cast
        from pycaw.api.audioclient import IAudioClient, WAVEFORMATEX
        enumerator, device = self.device()
        opened = device.GetId()
        client = cast(device.Activate(IAudioClient._iid_, CLSCTX_ALL, None), POINTER(IAudioClient))
        sound = WAVEFORMATEX(1, 1, RATE, RATE * 2, 2, 16, 0)
        client.Initialize(0, (LOOPBACK if self.playing else 0) | CONVERT | QUALITY, 10_000_000, 0, ct.byref(sound), None)
        interface = capture_interface()
        packets = cast(client.GetService(ct.byref(interface._iid_)), POINTER(interface))
        client.Start()
        self.working.set()
        look = time.monotonic() + 3
        try:
            while not self.closed.wait(.05):
                while packets.GetNextPacketSize():
                    data, frames, flags, _, _ = packets.GetBuffer()
                    pcm = bytes(frames * 2) if flags & SILENT else ct.string_at(data, frames * 2)
                    packets.ReleaseBuffer(frames)
                    self.heard(pcm)
                if time.monotonic() > look:
                    look = time.monotonic() + 3
                    if not self.wanted and enumerator.GetDefaultAudioEndpoint(0 if self.playing else 1, 0 if self.playing else 2).GetId() != opened:
                        return  # The user switched to other speakers or a headset.
        finally:
            client.Stop()

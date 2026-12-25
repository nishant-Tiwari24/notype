"""Turns down media in other programs while the user dictates. Only each program's own volume changes, never that of the PC."""

from functools import cached_property
import json
import os
import threading

from calls import CALLERS
import settings

LOW = .05
LOOK = .3  # Seconds between looks, so media that starts while the user speaks is turned down too


class Session:
    """One program's sound on one device, as in the Windows volume mixer."""

    def __init__(self, control):
        from pycaw.pycaw import ISimpleAudioVolume
        self.level = control.QueryInterface(ISimpleAudioVolume)
        self.name, self.process = control.GetSessionIdentifier(), control.GetProcessId()
        self.playing = control.GetState() == 1
        self.own = self.process in (0, os.getpid()) or control.IsSystemSoundsSession() == 0

    @cached_property
    def program(self):  # Looked up only when it matters, because it takes Windows a moment.
        from windows_input import program_of
        return program_of(self.process)

    def get(self):
        return self.level.GetMasterVolume()

    def set(self, volume):
        self.level.SetMasterVolume(volume, None)


def sessions():
    """Everything that can sound now, on every device. Needs COM on the calling thread."""
    from comtypes import CLSCTX_ALL, COMError
    from pycaw.pycaw import AudioUtilities, IAudioSessionControl2, IAudioSessionManager2
    found, devices = [], AudioUtilities.GetDeviceEnumerator().EnumAudioEndpoints(0, 1)
    for number in range(devices.GetCount()):
        manager = devices.Item(number).Activate(IAudioSessionManager2._iid_, CLSCTX_ALL, None).QueryInterface(IAudioSessionManager2)
        listed = manager.GetSessionEnumerator()
        for index in range(listed.GetCount()):
            try:
                found.append(Session(listed.GetSession(index).QueryInterface(IAudioSessionControl2)))
            except (OSError, COMError):
                continue  # It ended just now.
    return found


def lower(found, before, talking=(), save=lambda before: None):
    """Turn down what is playing, after noting and saving its volume in before. Calls keep theirs: programs for calls, and any that hears a microphone."""
    chosen = []
    for session in found:
        if session.playing and not session.own and session.name not in before and session.program not in talking \
                and not session.program.startswith(tuple(CALLERS)) and (volume := session.get()) > LOW + .005:
            before[session.name] = volume
            chosen.append(session)
    if chosen:
        save(before)
    for session in chosen:
        session.set(LOW)


def restore(found, before):
    """Give programs their volume back, unless the user has changed it meanwhile. One that is closed stays noted for when it returns,
    because Windows would remember the low volume for it."""
    for session in found:
        if session.name in before and abs(session.get() - LOW) < .005:
            session.set(before[session.name])
    for name in {session.name for session in found}:
        before.pop(name, None)


class MediaVolume:
    def __init__(self, file=None):
        """file remembers the volumes only while they are lowered, so a crash cannot leave a program quiet."""
        self.file = file or settings.FILE.with_name("lowered.json")
        self.lock, self.stop = threading.Lock(), threading.Event()
        self.stop.set()
        self.start()  # Puts right what a crash left behind, and gets everything loaded for the first dictation.

    def begin(self):
        self.end()
        self.stop = threading.Event()
        self.start()

    def start(self):
        self.thread = threading.Thread(target=self.run, args=(self.stop,), name="Media volume", daemon=True)
        self.thread.start()

    def end(self):
        self.stop.set()

    def close(self):
        self.end()
        if self.thread:
            self.thread.join(2)

    def run(self, stop):
        """A thread of its own, because asking Windows takes a moment and dictation must not wait."""
        import comtypes
        import pycaw.pycaw  # noqa: F401 - loading it takes up to a second
        from calls import microphone_users
        comtypes.CoInitialize()
        try:
            with self.lock:
                before = self.read()
                try:
                    while not stop.is_set():
                        found = sessions()
                        if any(session.playing and not session.own for session in found):
                            lower(found, before, microphone_users(), self.write)
                        stop.wait(LOOK)
                finally:
                    if before:
                        restore(sessions(), before)
                        self.write(before)
        except (OSError, comtypes.COMError):
            pass  # The volume is a comfort. Dictation goes on without it.

    def read(self):
        try:
            return {str(name): float(volume) for name, volume in json.loads(self.file.read_text(encoding="utf-8")).items() if 0 <= volume <= 1}
        except (OSError, ValueError, TypeError, AttributeError):
            return {}

    def write(self, before):
        if before:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            self.file.write_text(json.dumps(before), encoding="utf-8")
        else:
            self.file.unlink(missing_ok=True)

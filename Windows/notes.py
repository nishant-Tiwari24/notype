"""Where notes are kept: on this PC only, encrypted for the current Windows user."""

from dataclasses import asdict, fields
import json
from pathlib import Path
import time
import uuid

from history import protect
from meetings import Line, Note, Part
from settings import DIRECTORY


class NoteStore:
    def __init__(self, folder=None):
        self.folder = Path(folder) if folder is not None else DIRECTORY / "Notes"
        self.deleted = set()  # Whoever is still writing one of these must not bring it back.

    def new(self, **details):
        return Note(uuid.uuid4().hex, time.time(), **details)

    def write(self, name, content):
        self.folder.mkdir(parents=True, exist_ok=True)
        temporary = self.folder / f"{name}.tmp"
        temporary.write_bytes(protect(content))
        temporary.replace(self.folder / name)

    def save(self, note):
        if note.id in self.deleted:
            return
        self.write(f"{note.id}.note", json.dumps(asdict(note), ensure_ascii=False).encode("utf-8"))

    def load(self):
        """Every note, the newest first. One that cannot be read is skipped, never deleted."""
        found, known = [], {item.name for item in fields(Note)}
        for path in self.folder.glob("*.note"):
            try:
                data = json.loads(protect(path.read_bytes(), decrypt=True))
                note = Note(**{name: value for name, value in data.items() if name in known})
                note.lines = [Line(**line) for line in note.lines]
                found.append(note)
            except (OSError, ValueError, TypeError, AttributeError):
                continue
        return sorted(found, key=lambda note: note.created, reverse=True)

    def keep_sound(self, identifier, part):
        if identifier in self.deleted:
            return
        head = json.dumps([part.speaker, part.marks]).encode("utf-8")
        self.write(f"{identifier}-{time.time_ns()}.sound", len(head).to_bytes(4, "little") + head + part.pcm)

    def sounds(self, identifier):
        """What still has to be transcribed, the oldest first, as (file, Part)."""
        for path in sorted(self.folder.glob(f"{identifier}-*.sound")):
            try:
                content = protect(path.read_bytes(), decrypt=True)
                size = int.from_bytes(content[:4], "little")
                speaker, marks = json.loads(content[4:4 + size])
                yield path, Part(speaker, content[4 + size:], [tuple(mark) for mark in marks])
            except (OSError, ValueError, TypeError):
                continue

    @staticmethod
    def drop_sound(path):
        path.unlink(missing_ok=True)

    def delete(self, identifier):
        self.deleted.add(identifier)
        for path in (self.folder / f"{identifier}.note", *self.folder.glob(f"{identifier}-*.sound")):
            path.unlink(missing_ok=True)

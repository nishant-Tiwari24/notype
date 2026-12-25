"""What Notype has noticed about how you speak: totals and word counts, never sentences.

Kept on this PC, encrypted for the current Windows user, and only while the setting is on.
"""

from collections import Counter
from datetime import date, datetime
import json
from pathlib import Path
import threading
from tkinter.font import Font

from dictionary import terms, words
from history import protect
from settings import DIRECTORY
import theme
from theme import px

WORD_LIMIT = 2000
LEARNED_LIMIT = 100
NAME_LIMIT = 300
# Too common to say anything about a person.
COMMON = frozenset("""
a about after again all also am an and any are as at back be because been before being but by can can't come could did
didn't do does doesn't doing don't down each even every few for from get go going gonna good got had has have he her here
him his how i i'd i'll i'm i've if in into is isn't it it's its just know let let's like make many me more most much my need
no not now of off on one only or other our out over really right said say see she should so some something such take than
that that's the their them then there there's these they they're thing things think this those through to too two up us
very want was wasn't way we we'll we're we've well were what what's when where which while who why will with won't would yeah
yes yet you you'll you're you've your um uh hmm okay ok
""".split())


DAYS = frozenset("monday tuesday wednesday thursday friday saturday sunday january february march april may june july august "
                 "september october november december english".split())


def names(text):
    """Capitalized words inside sentences, joined when they follow each other: mostly people, places and products."""
    found, run = Counter(), []
    starts = True
    for token in text.split() + ["."]:
        word = next((word for word, _starts in words(token)), "")
        if (word[:1].isupper() and not starts and len(word) > 1 and word.casefold().replace("’", "'") not in COMMON | DAYS
                and not any(mark in word for mark in "@/\\_")):
            run.append(word)
            ended = token[-1] in ",;:.!?)"
        else:
            ended = True
        if ended and run:
            found[" ".join(run[:4])] += 1
            run = []
        starts = token.endswith((".", "!", "?", ":"))
    return found


def telling(text):
    """Count the words worth remembering."""
    found = Counter()
    for word, _ in words(text):
        word = word.casefold().replace("’", "'")
        if len(word) <= 40 and any(character.isalpha() for character in word) and word not in COMMON:
            found[word] += 1
    return found


class VoiceProfile:
    def __init__(self, path=None):
        self.path = Path(path) if path is not None else DIRECTORY / "voice-profile.dat"
        self.lock = threading.Lock()
        self.data = None

    def load(self):
        if self.data is None:
            blank = {"since": date.today().isoformat(), "spoken": 0, "dictations": 0, "seconds": 0.0,
                     "hours": [0] * 24, "words": {}, "names": {}, "learned": []}
            try:
                saved = json.loads(protect(self.path.read_bytes(), decrypt=True))
                blank.update({name: saved[name] for name in blank if isinstance(saved.get(name), type(blank[name]))})
            except (OSError, ValueError, AttributeError):
                pass  # None yet, or saved by another Windows user: start afresh.
            if len(blank["hours"]) != 24:
                blank["hours"] = [0] * 24
            self.data = blank
        return self.data

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_bytes(protect(json.dumps(self.data, ensure_ascii=False).encode("utf-8")))
        temporary.replace(self.path)

    def heard(self, text, seconds, cleaned=""):
        """Add one dictation and the names in its cleaned text. Runs on the dictation's own thread, after its text has been handed over."""
        spoken = len(words(text))
        if not spoken:
            return
        with self.lock:
            data = self.load()
            data["spoken"] += spoken
            data["dictations"] += 1
            data["seconds"] += seconds
            data["hours"][datetime.now().hour] += 1
            counts = Counter(data["words"])
            counts.update(telling(text))
            data["words"] = dict(counts.most_common(WORD_LIMIT))
            known = Counter(data["names"])
            known.update(names(cleaned))
            data["names"] = dict(known.most_common(NAME_LIMIT))
            self.save()

    def learned(self, pairs):
        """Remember [(heard, meant)] spellings that joined the dictionary."""
        with self.lock:
            data = self.load()
            new = {meant for _, meant in pairs}
            data["learned"] = ([[heard, meant, date.today().isoformat()] for heard, meant in pairs]
                               + [entry for entry in data["learned"] if entry[1] not in new])[:LEARNED_LIMIT]
            self.save()

    def clear(self):
        with self.lock:
            self.data = None
            self.path.unlink(missing_ok=True)

    def summary(self, vocabulary=""):
        """What the page shows."""
        with self.lock:
            data = self.load()
            known = terms(vocabulary)
            spelling = {term.casefold(): term for term in known}
            top = sorted(data["words"].items(), key=lambda item: (-item[1], item[0]))[:8]
            busiest = max(range(24), key=data["hours"].__getitem__)
            return {"spoken": data["spoken"], "dictations": data["dictations"], "since": data["since"],
                    "pace": round(data["spoken"] * 60 / data["seconds"]) if data["seconds"] >= 1 else 0,
                    "hour": busiest if data["hours"][busiest] else None,
                    "words": [(spelling.get(word, word), count) for word, count in top],
                    "names": [name for name, count in sorted(data["names"].items(), key=lambda item: (-item[1], item[0]))
                              if count > 1][:24],
                    "learned": [entry for entry in data["learned"] if entry[1] in known]}


def clock(hour):
    return f"{hour % 12 or 12} {'AM' if hour < 12 else 'PM'}"


def day(iso):
    value = date.fromisoformat(iso)
    return f"{value.day} {value:%b}"


class Drawing(theme.Card):
    """Rows that draw their own contents, like the settings rows, instead of holding many widgets."""

    def __init__(self, parent):
        super().__init__(parent)
        root = self._root()
        self.big = Font(root, family=theme.SERIF, size=26)
        self.plain = Font(root, family=theme.SANS, size=10)
        self.small = Font(root, family=theme.SANS, size=9)
        self.content = None

    def show(self, content):
        if content != self.content:
            self.content = content
            self.arrange()

    def arrange(self):
        width = self.winfo_width()
        if width < px(60) or self.content is None:
            return
        self.delete("surface")
        self.create_line(0, 0, width, 0, fill=theme.LINE, tags="surface")
        self.fit(self.draw(width, 0))

    def write(self, x, y, text, font, color=theme.INK, anchor="nw", room=None):
        if room and font.measure(text) > room:
            while text and font.measure(text + "…") > room:
                text = text[:-1]
            text += "…"
        self.create_text(x, y, text=text, font=font, fill=color, anchor=anchor, tags="surface")


class Figures(Drawing):
    """Four headline facts: [(caption, value, detail)]."""

    def draw(self, width, side):
        column = (width - 2 * side) // len(self.content)
        for index, (caption, value, detail) in enumerate(self.content):
            x, room = side + index * column, column - px(14)
            if index:
                self.create_line(x - px(12), px(18), x - px(12), px(92), fill=theme.LINE, tags="surface")
            self.write(x, px(16), caption, self.small, theme.SOFT, room=room)
            self.write(x, px(32), value, self.big, theme.INK, room=room)
            self.write(x, px(78), detail, self.small, theme.SOFT, room=room)
        return px(108)


class Bars(Drawing):
    """Words by how often they are used: [(word, count)]."""

    def draw(self, width, side):
        y, label, number = px(14), px(150), px(44)
        if not self.content:
            self.write(side, y, "Your most used words appear here as you dictate.", self.plain, theme.SOFT)
            return px(48)
        track, most = width - 2 * side - label - number, self.content[0][1]
        for word, count in self.content:
            middle, half = y + px(13), px(5)
            self.write(side, middle, word, self.plain, anchor="w", room=label - px(12))
            length = max(px(10), round(track * count / most))
            self.create_line(side + label + half, middle, side + label + length - half, middle, width=2 * half,
                             fill=theme.INK, capstyle="round", tags="surface")
            self.write(width - side, middle, f"{count:,}", self.small, theme.SOFT, anchor="e")
            y += px(26)
        return y + px(12)


class Lessons(Drawing):
    """Spellings learned from corrections: [(heard, meant, date)]."""

    def draw(self, width, side):
        y = px(12)
        if not self.content:
            self.write(side, y + px(2), "Fix a word Notype got wrong and it appears here.", self.plain, theme.SOFT)
            return px(48)
        for index, (heard, meant, learned) in enumerate(self.content):
            if index:
                self.create_line(side, y, width - side, y, fill=theme.LINE, tags="surface")
            middle = y + px(17)
            self.write(side, middle, meant, self.plain, anchor="w", room=width // 3)
            self.write(side + width // 3 + px(12), middle, f"was heard as “{heard}”", self.small, theme.SOFT, anchor="w", room=width // 3)
            self.write(width - side, middle, day(learned), self.small, theme.SOFT, anchor="e")
            y += px(34)
        return y + px(10)


class Names(Drawing):
    """Names flowing over as many lines as they need."""

    def draw(self, width, side):
        x, y = side, px(14)
        if not self.content:
            self.write(side, y, "People, places and products you mention more than once appear here.", self.plain, theme.SOFT)
            return px(48)
        for name in self.content:
            name = name if len(name) <= 30 else name[:29] + "…"
            length = self.plain.measure(name) + px(20)
            if x > side and x + length > width - side:
                x, y = side, y + px(34)
            self.create_line(x + px(12), y + px(13), x + length - px(12), y + px(13), width=px(25), fill=theme.TINT,
                             capstyle="round", tags="surface")
            self.write(x + length // 2, y + px(13), name, self.plain, anchor="center")
            x += length + px(8)
        return y + px(40)


class ProfilePage:
    def __init__(self, parent, profile):
        self.profile = profile
        self.figures = Figures(parent)
        theme.label(parent, "Words you use most", "Heading.").pack(anchor="w", pady=px(4, 2))
        theme.wrapped(parent, "Everyday words such as “the” and “and” are left out.", "Hint.").pack(fill="x", pady=px(0, 8))
        self.bars = Bars(parent)
        theme.label(parent, "People, places and names", "Heading.").pack(anchor="w", pady=px(4, 8))
        self.names = Names(parent)
        theme.label(parent, "Learned from your corrections", "Heading.").pack(anchor="w", pady=px(4, 8))
        self.lessons = Lessons(parent)

    def refresh(self, vocabulary):
        facts = self.profile.summary(vocabulary)
        top = facts["words"][0] if facts["words"] else None
        self.figures.show([
            ("Most used word", top[0] if top else "–", f"{top[1]:,} {'time' if top[1] == 1 else 'times'}" if top else "Nothing yet"),
            ("Words spoken", f"{facts['spoken']:,}", f"since {day(facts['since'])}"),
            ("Speaking pace", str(facts["pace"] or "–"), "words a minute"),
            ("Busiest hour", clock(facts["hour"]) if facts["hour"] is not None else "–",
             f"{facts['dictations']:,} {'dictation' if facts['dictations'] == 1 else 'dictations'}")])
        self.bars.show(facts["words"])
        self.names.show(facts["names"])
        self.lessons.show(facts["learned"][:12])

"""File names said aloud, such as "app dot py", matched to the names on screen. No Windows calls, so every version can share it."""

from difflib import SequenceMatcher
import re

FILE = re.compile(r"(?<![\w./\\-])[\w-][\w.-]*\.[A-Za-z][A-Za-z0-9]{0,7}(?![\w-])")
CLOSE = .85
MOST = 400


def found_in(text):
    """The file names in a tab, a tree row or a window title."""
    return FILE.findall(text[:300])


def key(words):
    """How a name sounds: letters and digits only, without the spoken separators."""
    words = re.sub(r"\b(?:underscore|dash|hyphen|dot)\b", " ", words.casefold())
    return "".join(character for character in words if character.isalnum())


def pick(sound, sounds):
    """The one name that sounds like this, or None when another name could be meant."""
    alike = [name for name, other in sounds.items() if other == sound]
    if len(alike) != 1:
        return None
    for name, (stem, ending) in sounds.items():
        if name != alike[0] and ending == sound[1] and SequenceMatcher(None, stem + "." + ending, ".".join(sound)).ratio() >= CLOSE:
            return None
    return alike[0]


def apply(text, names):
    """Write spoken file names the way they are on screen. Anything unclear stays as it was said."""
    if not names or not re.search(r"\bdot\b|\.\w", text, re.I):
        return text
    sounds = {name: (key(name.rpartition(".")[0]), name.rpartition(".")[2].casefold()) for name in list(dict.fromkeys(names))[:MOST]}
    endings = sorted({ending for _, ending in sounds.values()}, key=len, reverse=True)
    if not endings:
        return text
    spoken = "|".join(r"\s?".join(map(re.escape, ending)) for ending in endings)
    end = 0
    result = []
    for match in re.finditer(rf"(?:\s+dot\s+|\.)({spoken})(?!\w)", text, re.I):
        ending = "".join(match[1].split()).casefold()
        before = text[end:match.start()]
        starts = [word.start() for word in re.finditer(r"[\w-][\w.-]*", before)][-8:]
        for start in starts:  # The longest match wins.
            name = pick((key(before[start:]), ending), sounds) if not re.search(r"[^\w\s.-]|\.\s", before[start:]) else None
            if name:
                result += before[:start], name
                end = match.end()
                break
    return "".join(result) + text[end:]

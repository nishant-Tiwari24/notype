"""The personal dictionary: spelling hints, fixed replacements, and terms learned from corrections."""

from difflib import SequenceMatcher
import re
import threading

ARROW = "=>"
HINT_LIMIT = 600  # Whisper reads at most 224 prompt tokens.


def entries(vocabulary):
    """Yield (heard, term) for each line. A plain line has no heard spelling."""
    for line in vocabulary.splitlines():
        heard, arrow, term = line.partition(ARROW)
        heard, term = (heard.strip(), term.strip()) if arrow else ("", line.strip())
        if term:
            yield heard, term


def rows_to_text(rows):
    """Store (heard, term) entries as the lines that every version of Notype reads."""
    lines = []
    for heard, term in rows:
        heard, term = " ".join(heard.split()), " ".join(term.split())
        if not term:
            raise ValueError("Enter the word as it should be written.")
        if ARROW in heard + term:
            raise ValueError("A word cannot contain =>.")
        lines.append(f"{heard} {ARROW} {term}" if heard else term)
    return "\n".join(dict.fromkeys(lines))


def terms(vocabulary):
    return list(dict.fromkeys(term for _, term in entries(vocabulary)))


def spelling_hint(vocabulary):
    """The newest terms that fit in a speech model prompt."""
    chosen, length = [], 0
    for term in reversed(terms(vocabulary)):
        length += len(term) + 2
        if length > HINT_LIMIT:
            break
        chosen.insert(0, " ".join(term.split()))
    return ", ".join(chosen)


def distinctive(term):
    """True for spellings such as GitHub, NVIDIA or gpt4, whose casing is never an ordinary word's."""
    return any(character.isupper() or character.isdigit() for character in term[1:])


def apply(text, vocabulary):
    """Use the dictionary's spellings, on whole words only."""
    folded = text.casefold()
    for heard, term in entries(vocabulary):
        for spelling, flags in ((heard, 0), (term if distinctive(term) else "", re.I)):
            if spelling and spelling.casefold() in folded:  # Most of a long list is not in the text.
                text = re.sub(rf"(?<!\w){re.escape(spelling)}(?!\w)", lambda _match: term, text, flags=flags)
                folded = text.casefold()
    return text


def words(text):
    """Words without surrounding punctuation, each with whether it starts a sentence."""
    result, starts = [], True
    for token in text.split():
        word = token.strip(".,;:!?\"'()[]{}<>“”‘’…*-–—")
        if word:
            result.append((word, starts))
            starts = False
        starts = starts or token.endswith((".", "!", "?", ":"))
    return result


def corrections(before, after):
    """Return [(heard, meant, is_name)] for respelled words; rewrites, additions and deletions are ignored."""
    old, new = words(before), words(after)
    found, replaced = [], 0
    matcher = SequenceMatcher(None, [word for word, _ in old], [word for word, _ in new], autojunk=False)
    for operation, a, b, c, d in matcher.get_opcodes():
        if operation != "replace":
            continue
        replaced += b - a
        if b - a > 3 or d - c > 3:
            continue
        # Adjacent corrections arrive as one block; equal lengths are paired word by word.
        pairs = [(a + i, a + i + 1, c + i, c + i + 1) for i in range(b - a)] if b - a == d - c else [(a, b, c, d)]
        for first, last, start, end in pairs:
            heard = " ".join(word for word, _ in old[first:last])
            meant = " ".join(word for word, _ in new[start:end])
            name = distinctive(meant) or meant[0].isupper()  # At the start of a sentence this may be an ordinary word.
            same = heard.casefold() == meant.casefold()
            alike = SequenceMatcher(None, heard.casefold().replace(" ", ""), meant.casefold().replace(" ", "")).ratio()
            if (len(meant) < 3 or len(meant) > 60 or not any(character.isalpha() for character in meant)
                    or same and not distinctive(meant) or alike < (.7 if not name or heard[0].isupper() else .5)):
                continue
            found.append((heard, meant, name))
    return [] if replaced > max(3, len(old) * .3) else found


def learn(vocabulary, learned, mistaken=()):
    """Drop mistaken terms and add corrected terms as spelling hints. They are never fixed replacements, as an edit may be a change of mind."""
    if mistaken:
        vocabulary = "\n".join(line for line in vocabulary.splitlines() if line.strip() not in mistaken)
    known = terms(vocabulary)
    new = [term for term in dict.fromkeys(learned) if term not in known]
    return "\n".join([vocabulary.rstrip()] * bool(vocabulary.strip()) + new) if new else vocabulary


class CorrectionWatcher:
    """Watch the text Notype just inserted, in memory only, until the user leaves the field."""

    INTERVAL = .8
    LIMIT = 90

    def __init__(self, read, text, report):
        """read() returns the field's text, or None once it is no longer the focused, readable field."""
        self.read, self.text, self.report = read, " ".join(text.split()), report
        self.stopped = threading.Event()
        threading.Thread(target=self.run, daemon=True).start()

    def stop(self):
        self.stopped.set()

    def region(self, field):
        if not field.startswith(self.before) or not field.endswith(self.after):
            return None
        return field[len(self.before):len(field) - len(self.after) or None]

    def locate(self):
        """Find the inserted text; slow apps may need a moment to show it."""
        for _ in range(4):
            if self.stopped.wait(.4):
                return False
            field = self.read()
            if field is None:
                return False
            field = " ".join(field.split())
            position = field.rfind(self.text)
            if position >= 0:
                self.before, self.after = field[:position], field[position + len(self.text):]
                return True
        return False

    def run(self):
        if not self.text or not self.locate():
            return
        known = latest = self.text
        steady = 0
        for _ in range(round(self.LIMIT / self.INTERVAL)):
            if self.stopped.wait(self.INTERVAL):
                break
            field = self.read()
            current = self.region(" ".join(field.split())) if field is not None else None
            if current is None:
                break  # The user left, sent the message, or edited elsewhere.
            steady = steady + 1 if current == latest else 0
            latest = current
            if steady == 3 and latest != known:
                self.finish(known, latest)
                known = latest
        self.finish(known, latest)

    def finish(self, before, after):
        found = corrections(before, after) if before != after else []
        if found:
            self.report(found)

"""Clean the finished sentences of a long dictation while the speaker goes on, so only the end is left when they stop. No Windows calls."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import re
import threading

from pipeline import chosen_level, process_text
import provider
from routing import route_transcript, split_submit
from transcript import CORRECTED

WORDS = 30  # About twelve seconds of speech.
PROMPT_WORDS = 160  # A prompt for an AI is better when it is written in one go, unless it is long.
SPARE_REQUESTS = 40  # Below this many cleanups left today, they are kept for whole dictations.
PATIENCE = 8
SENTENCES = re.compile(r".*[.!?।…][\"”')\]]*(?=\s|$)", re.S)
# Taking something back may reach into a part that is already written, so then the whole text is cleaned together.
TAKES_BACK = re.compile(CORRECTED.pattern + r"|\bnahi,? nahi\b|\bruko\b|नहीं,? नहीं|\b(?:as|like) i said\b|\bgo(?:ing)? back to\b", re.I)
ITEM = re.compile(r"(?:[-•*]|\d+[.)])\s")


def join(parts):
    """Put the written parts together: a list goes on line by line, and anything else goes on in the sentence flow."""
    text = ""
    for part in filter(None, (part.strip() for part in parts)):
        if not text:
            text = part
            continue
        in_list = ITEM.match(text.rsplit("\n", 1)[-1])
        gap = "\n" if ITEM.match(part) else "\n\n" if in_list or "\n" in part else " "
        text += gap + part
    return text


class Draft:
    def __init__(self, settings, key, preference, spares, snapshot, apps=lambda: ()):
        """snapshot() and apps() describe where the text is going. They are asked on a background thread."""
        self.settings, self.key, self.preference, self.spares = settings, key, preference, spares
        self.snapshot, self.apps = snapshot, apps
        self.heard, self.taken = "", 0  # The transcript so far, and how much of it has been handed over to be written.
        self.blocks = []  # (spoken, future)
        self.whole = False  # Set when the whole text has to be cleaned together at the end.
        self.lock = threading.Lock()
        self.pool = ThreadPoolExecutor(2, "Draft")

    def add(self, part):
        """Take in the next piece of the transcript, and start writing what is complete."""
        with self.lock:
            self.heard = f"{self.heard} {part}".strip()
            if self.whole:
                return
            pending = self.heard[self.taken:]
            ready = SENTENCES.match(pending)
            snapshot = self.snapshot()
            words = PROMPT_WORDS if snapshot.place == "ai" and self.settings.match_tone else WORDS
            if not ready or len(ready[0].split()) < words:
                return
            if not self.suits(snapshot, ready[0]):
                self.whole = True
                return
            before = self.before()
            self.taken += len(ready[0])
            self.blocks.append((ready[0].strip(), self.pool.submit(self.write, ready[0], snapshot, before)))

    def suits(self, snapshot, text):
        settings = self.settings
        left = provider.LEFT.get((settings.cleanup_url, "/chat/completions"), SPARE_REQUESTS)
        return (chosen_level(settings, snapshot, self.preference) in ("Light", "Medium") and not snapshot.password
                and not (settings.edit_mode and snapshot.selected)
                and not (snapshot.image and not snapshot.summary) and (left >= SPARE_REQUESTS or bool(self.spares))
                and not split_submit(text, settings.press_enter)[1]
                and not (self.blocks and TAKES_BACK.search(text))
                and not (not self.blocks and settings.voice_routing and route_transcript(text, self.apps())))

    def before(self):
        """The end of what is already written, or of what was said when that is not ready yet."""
        if not self.blocks:
            return ""
        spoken, future = self.blocks[-1]
        done = future.done() and not future.cancelled() and not future.exception() and future.result().text
        return (done or spoken)[-300:]

    def write(self, text, snapshot, before, last=False):
        settings = self.settings if last else replace(self.settings, press_enter=False)
        return process_text(text.strip(), replace(settings, voice_routing=False), self.key, snapshot, self.preference, (),
                            self.spares, before)

    def finish(self, raw, snapshot):
        """The finished Result, or None when the whole transcript should be cleaned in one go."""
        with self.lock:
            self.pool.shutdown(wait=False)
            raw = raw.strip()
            tail = raw[self.taken:].strip()
            if (self.whole or not self.blocks or raw[:self.taken] != self.heard[:self.taken] or TAKES_BACK.search(tail)
                    or snapshot.selected or snapshot.password):
                return None
            last = self.write(tail, snapshot, self.before(), last=True) if tail else None
            try:
                results = [future.result(PATIENCE) for _, future in self.blocks]
            except Exception:  # Too slow, or failed: the whole text is cleaned in one go.
                return None
            if any(result.uncleaned for result in results):
                return None
            results += [last] if last else []
            return replace(results[-1], text=join(result.text for result in results), raw=raw,
                           spoken=" ".join(filter(None, (result.spoken for result in results))),
                           warning="".join(dict.fromkeys(result.warning for result in results)))

    def cancel(self):
        self.whole = True
        self.pool.shutdown(wait=False, cancel_futures=True)

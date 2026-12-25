"""Notype's own sounds, made from numbers: a tick when it starts and stops listening, and a soft pop when the words land. No Windows calls."""

from array import array
from functools import lru_cache
import math
import random

RATE = 32000
NOTES = (520, 584, 656)  # The pop varies a little, so it never sounds like the same recording twice.


def ring(seconds, *partials):
    """Fading tones: (frequency, loudness, seconds until it has faded to a third)."""
    return [sum(loud * math.sin(2 * math.pi * pitch * i / RATE) * math.exp(-i / RATE / fade) for pitch, loud, fade in partials)
            for i in range(int(RATE * seconds))]


def blip(seconds, start, end, loud, fade):
    """One clean tone that glides from start to end. It swells for a moment instead of clicking, and has no noise in it."""
    made, phase, count = [], 0.0, int(RATE * seconds)
    for i in range(count):
        phase += 2 * math.pi * (start + (end - start) * i / count) / RATE
        swell = .5 - .5 * math.cos(math.pi * min(1, i / RATE / .0015))
        made.append(loud * math.sin(phase) * swell * math.exp(-i / RATE / fade))
    return made


@lru_cache(maxsize=16)
def samples(name, note=0):
    if name == "down":
        made = blip(.022, 1500, 1350, .6, .0045)
    elif name == "up":
        made = blip(.02, 1150, 1050, .4, .004)
    elif name == "landed":
        made = blip(.09, NOTES[note], NOTES[note] * 1.9, .5, .02)
    else:  # A question for the user: two notes going up
        bar = ring(.5, (784, .3, .12), (784 * 3.93, .05, .02))
        later = [0.0] * int(RATE * .13) + ring(.5, (1175, .3, .14), (1175 * 3.93, .05, .02))
        made = [a + b for a, b in zip(bar + [0.0] * (len(later) - len(bar)), later)]
    ends = int(RATE * .004)
    return [sample * min(1, i / 16, (len(made) - i) / ends) for i, sample in enumerate(made)]


def pcm(name, volume, note=None):
    """16-bit sound at a volume from 0 to 100."""
    chosen = samples(name, random.randrange(len(NOTES)) if note is None and name == "landed" else note or 0)
    return array("h", (round(max(-1, min(1, sample)) * 11000 * volume / 100) for sample in chosen)).tobytes()

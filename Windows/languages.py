"""The languages the user speaks. No Windows calls, so every version of Notype can share these rules."""

from collections import Counter

NAMES = {
    "en": "English", "hi": "Hindi", "es": "Spanish", "fr": "French", "de": "German", "pt": "Portuguese", "it": "Italian",
    "ar": "Arabic", "bn": "Bengali", "bg": "Bulgarian", "ca": "Catalan", "zh": "Chinese", "hr": "Croatian", "cs": "Czech",
    "da": "Danish", "nl": "Dutch", "et": "Estonian", "fi": "Finnish", "el": "Greek", "gu": "Gujarati", "he": "Hebrew",
    "hu": "Hungarian", "id": "Indonesian", "ja": "Japanese", "kn": "Kannada", "ko": "Korean", "lv": "Latvian", "lt": "Lithuanian",
    "ms": "Malay", "ml": "Malayalam", "mr": "Marathi", "ne": "Nepali", "no": "Norwegian", "fa": "Persian", "pl": "Polish",
    "pa": "Punjabi", "ro": "Romanian", "ru": "Russian", "sr": "Serbian", "sk": "Slovak", "sl": "Slovenian", "sw": "Swahili",
    "sv": "Swedish", "tl": "Tagalog", "ta": "Tamil", "te": "Telugu", "th": "Thai", "tr": "Turkish", "uk": "Ukrainian", "ur": "Urdu",
    "vi": "Vietnamese", "cy": "Welsh",
}
CODES = {name.casefold(): code for code, name in NAMES.items()}
# Spoken Hindi and Urdu sound alike, so one is often reported as the other.
SOUNDS_LIKE = {"ur": "hi", "hi": "ur"}
USED = Counter()  # Counted for this session only.


def listed(text):
    """The language codes in a saved list such as "en, hi"."""
    return list(dict.fromkeys(code for part in text.replace(",", " ").split() if (code := part.strip().lower())))


def code_for(reported):
    """Services report a language as a name or a code. Anything unknown comes back as it is."""
    reported = str(reported or "").strip().casefold()
    return CODES.get(reported, reported.split("-")[0])


def better(reported, spoken):
    """The listed language to ask for when the service heard one the user does not speak, or None when it is fine."""
    heard = code_for(reported)
    if not heard or len(spoken) < 2:
        return None
    if heard in spoken:
        USED[heard] += 1
        return None
    return SOUNDS_LIKE.get(heard) if SOUNDS_LIKE.get(heard) in spoken else max(spoken, key=lambda code: USED[code])

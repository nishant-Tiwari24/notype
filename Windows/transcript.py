"""Windows port of the Mac client's deterministic transcript safeguards."""

import re
import unicodedata

from subtitle_credits import CREDITS

HALLUCINATIONS = {"thank you", "thank you for watching", "thank you very much", "thank you so much",
                  "thanks for watching", "please subscribe", "like and subscribe", "subtitles by",
                  "subtitles by the amara.org community", "you"}
MARKERS = set("ask answer compose create draft email generate make message prompt reply respond response summarize tell translate write claude chatgpt ai llm".split())
STOP_WORDS = set("a an and are as at be but by can could for from had has have he her him his i if in into is it its just me my of on or our please she so that the their them then there this to um uh was we were what when where who with would you your".split())
PREAMBLE = re.compile(r"^\s*(sure|certainly|absolutely|here(?:'s| is)|i(?:'d| would) be happy to|i can)\b", re.I)


def normalize(text):
    folded = unicodedata.normalize("NFKD", text.casefold())
    stripped = "".join(character for character in folded if not unicodedata.combining(character))
    return " ".join("".join(character if character.isalnum() else " " for character in stripped).split())


NORMALIZED_CREDITS = {normalize(credit) for credit in CREDITS}
NORMALIZED_HALLUCINATIONS = {normalize(phrase) for phrase in HALLUCINATIONS}


def is_subtitle_credit(text):
    value = normalize(text)
    if value in NORMALIZED_CREDITS:
        return True
    prefix, separator, year = value.rpartition(" ")
    return bool(separator and re.fullmatch(r"(?:19|20)\d{2}", year) and prefix in NORMALIZED_CREDITS)


def hallucination(text, payload):
    return (normalize(text) in NORMALIZED_HALLUCINATIONS or is_subtitle_credit(text)) and silent(payload)


def silent(payload):
    """True when the speech model itself doubts that every segment contains speech."""
    segments = payload.get("segments")
    if not isinstance(segments, list) or not segments:
        return False
    for segment in segments:
        probability = segment.get("no_speech_prob") if isinstance(segment, dict) else None
        if isinstance(probability, bool) or not isinstance(probability, (int, float)) or not 0.1 <= probability <= 1.0:
            return False
    return True


def safe_text(text):
    text = text.encode("utf-16-le", errors="replace").decode("utf-16-le")
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text).strip()


def sanitize_cleanup(text, exact_translation=False, edit=False):
    result = safe_text(text)
    if not edit and len(result) > 1 and result.startswith('"') and result.endswith('"'):
        result = result[1:-1].strip()
    return "" if not exact_translation and result == "EMPTY" else result


# Taking something back legitimately removes most of what was said.
CORRECTED = re.compile(r"\b(?:scratch(?:ed)?|delete|strike|forget|never ?mind) (?:all )?(?:that|this|it)\b|\bstart (?:over|again)\b"
                       r"|\bno,? (?:wait|actually|sorry)\b|\bwait,? no\b|\bactually,? no\b|\bmake that\b|\bor rather\b", re.I)
TAKEN_BACK = re.compile(r"\b(?:scratch(?:ed)?|delete|strike|forget|never ?mind)(?: all)? (?:that|this|it)\W*$", re.I)


def distrust_empty(raw):
    return not TAKEN_BACK.search(raw) and sum(character.isalnum() for character in raw) >= 60


def passages(text):
    words = text.casefold().split()
    return {" ".join(words[index:index + 12]) for index in range(len(words) - 11)}


def echoes_prompt(output, raw, prompt_parts):
    unspoken = passages(output) - passages(raw)
    return bool(unspoken and any(unspoken & passages(part) for part in prompt_parts if part))


def leads_with_preamble(text):
    # Cleanup drops leading filler and false starts ("Um, sure, I can", "I, I can"),
    # so a preamble the speaker said may sit a few words into the raw transcript.
    words = text.split()
    return any(PREAMBLE.match(" ".join(words[index:])) for index in range(min(4, len(words))))


def significant_tokens(text):
    return {word for word in normalize(text).split() if len(word) > 1 and word not in STOP_WORDS}


# What is left of a contraction once its apostrophe is gone, as in "we ll".
CONTRACTED = {"ll", "re", "ve", "don", "doesn", "didn", "isn", "aren", "wasn", "won", "can", "couldn", "wouldn", "shouldn", "haven",
              "hasn", "not", "do", "does", "did", "will", "should", "going", "gonna"}
ASKS = re.compile(r"^\W*(?:(?:um|uh|so|ok|okay|hey|well|and|but|yeah)\b\W*)*"
                  r"(?:who|what|whats|where|why|how|which|is|are|do|does|did|can|could|will|would|should)\b", re.I)


def invented(raw, cleaned):
    """The words in the output that the speaker did not say in any form, and all the words that count."""
    spoken = {word[:4] for word in normalize(raw).split()}
    counted = {word for word in normalize(cleaned).split() if word not in STOP_WORDS | CONTRACTED and (len(word) > 1 or word.isdigit())}
    return {word for word in counted if word[:4] not in spoken}, counted


LIMITS = r"\b(?:not|never|without|except|unless|only|cannot|\w+n['’]t|none|nothing|avoid(?:s|ed|ing)?|skip(?:s|ped|ping)?|exclud(?:es?|ed|ing)|ignor(?:es?|ed|ing))\b"
NUMBERS = "zero one two three four five six seven eight nine ten eleven twelve".split()
PADDING = {"like", "okay", "ok", "yeah", "basically", "actually", "really", "know", "mean", "kind", "sort", "thing", "want", "need", "also"}


def drops_details(raw, cleaned, translated=False):
    """True when a prompt for another AI lost a number, a limit or much of what was said."""
    if CORRECTED.search(raw):
        return False
    figures = [set(re.findall(r"\d+", re.sub(r"(?<=\d),(?=\d{3})", "", text))) for text in (raw, cleaned)]
    written = {str(value) for value, word in enumerate(NUMBERS) if re.search(rf"\b{word}\b", cleaned, re.I)}  # "2" may become "two".
    if figures[0] - figures[1] - written:
        return True
    if translated:
        return False
    spoken = re.sub(r"\b(\S+)(?:\W+\1\b)+", r"\1", raw, flags=re.I)  # "don't don't use" is one condition.
    if len(re.findall(LIMITS, spoken, re.I)) > len(re.findall(LIMITS + r"|\bno\b", cleaned, re.I)):
        return True
    kept = {word[:4] for word in normalize(cleaned).split()}
    said = significant_tokens(raw) - PADDING
    return len(said) > 6 and sum(word[:4] in kept for word in said) * 2 < len(said)


def executed_instruction(raw, cleaned, language="", level="Light"):
    if language.strip():
        return False
    if level in ("Medium", "High"):
        # Shortening drops words but brings in few new ones. An answer is mostly new words, or turns a question into a statement.
        new, counted = invented(raw, cleaned)
        written = {word for word in counted if not any(character.isdigit() for character in word)}
        return bool(PREAMBLE.match(cleaned) and not leads_with_preamble(raw) or len(new & written) * 2 > len(written) or
                    new and "?" not in cleaned and ("?" in raw or ASKS.match(raw)))
    raw_tokens, cleaned_tokens = significant_tokens(raw), significant_tokens(cleaned)
    raw_markers = raw_tokens & MARKERS
    if not raw_tokens or not cleaned_tokens or not raw_markers:
        return False
    overlap = len(raw_tokens & cleaned_tokens) / len(raw_tokens)
    return bool(PREAMBLE.match(cleaned) and not leads_with_preamble(raw) or
                not CORRECTED.search(raw) and not (raw_markers & cleaned_tokens) and overlap < 0.35)

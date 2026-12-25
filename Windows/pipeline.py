"""Shared dictation decisions, with explicit routing and fail-safe edit behavior."""

from dataclasses import dataclass
from concurrent.futures import TimeoutError as StillWaiting
import threading
import time

from ahead import split
import assistant
from context import Snapshot
import dictionary
import filenames
from languages import better, listed
from letters import block_text, compose
from overflow import UPLOAD
from prompts import tone
from provider import BASE_URL, ProviderError, cleanup, summarize_context, transcribe
from routing import Route, fill_snippets, hold_snippets, macro_text, route_transcript, split_submit
from settings import OLD_LEVELS
from transcript import wants_strong_prompt

CONTEXT_WAIT = .25  # Seconds to wait for a screenshot summary once the speech is transcribed.
VOCABULARY_SENT = 300  # The newest terms. The whole list is still applied on this PC, whatever its length.
SPARE_MODELS = {"whisper-large-v3": "whisper-large-v3-turbo", "whisper-large-v3-turbo": "whisper-large-v3"}  # Groq limits each by itself.
COOLDOWNS = {}
COOLDOWN_LOCK = threading.Lock()


def resting(base, model):
    """Seconds until a service that was down or over its limit is asked first again."""
    with COOLDOWN_LOCK:
        return max(0, COOLDOWNS.get((base, model), 0) - time.monotonic())


def cooling_down(base, model):
    return resting(base, model) > 0


def cool_down(base, model, error):
    with COOLDOWN_LOCK:
        COOLDOWNS[base, model] = time.monotonic() + error.retry_after


def remember_rate_limit(base, model, error):
    if error.status == 429:
        cool_down(base, model, error)


@dataclass(frozen=True)
class Result:
    text: str
    raw: str
    snapshot: Snapshot
    warning: str = ""
    edit: bool = False
    original_field: bool = False
    route: Route | None = None
    submit: bool = False
    pieces: list | None = None
    rewrite: str = ""  # The saved rewrite that made this text.
    spoken: str = ""  # The words before cleanup, without any spoken command to Notype.
    uncleaned: bool = False  # No service could clean it.
    stronger: bool = False  # A loosely spoken request became a full prompt.


class PipelineFailure(ProviderError):
    def __init__(self, message, raw):
        super().__init__(message)
        self.raw = raw


def groq_spares(settings):
    """Groq counts each model's daily requests apart, so its other models take over with the same key. Off without a fallback model."""
    if settings.cleanup_url != BASE_URL or not settings.fallback_model.strip():
        return []
    return [model for model in ("openai/gpt-oss-20b", "openai/gpt-oss-120b") if model not in (settings.cleanup_model, settings.fallback_model)]


def speech_to_text(audio, settings, key, previous="", backup_key="", spares=()):
    limit = settings.max_audio_mb * 1_000_000  # For each upload, not for the recording.
    if spares and limit > UPLOAD:
        limit = UPLOAD
    if len(audio) > limit:
        text = ""
        for part in split(audio, limit):
            text = f"{text} {speech_to_text(part, settings, key, text[-200:] or previous, backup_key, spares)}".strip()
        return text
    hint = " ".join(f"{dictionary.spelling_hint(settings.vocabulary)}. {previous}".split()).strip(". ")
    # Bytes per second are in the WAV header. Uploading and transcribing both take longer for longer recordings.
    patience = 6 + .5 * len(audio) / (int.from_bytes(audio[28:32], "little") or 32000)
    main = settings.transcription_url, settings.transcription_model
    services = [(*main, key)]
    if settings.backup_url:
        services.append((settings.backup_url, settings.backup_model, backup_key))
    elif settings.transcription_url == BASE_URL and settings.transcription_model in SPARE_MODELS:
        services.append((BASE_URL, SPARE_MODELS[settings.transcription_model], key))
    services += [(spare.speech_url, spare.speech_model, spare.key) for spare in spares]
    services.sort(key=lambda service: resting(*service[:2]))
    failure = None
    for position, (url, model, secret) in enumerate(services):
        waiting = min(120, patience) if position < len(services) - 1 else max(60, patience)
        try:
            return in_a_spoken_language(audio, secret, url, model, listed(settings.languages), hint, waiting)
        except ProviderError as error:
            if (url, model) == main:
                if len(services) == 1 or not error.unavailable:
                    raise
                failure = error
            if error.unavailable:
                cool_down(url, model, error)
            failure = failure or error
    raise failure


def in_a_spoken_language(audio, key, url, model, spoken, hint, timeout):
    """Let the service detect the language. If it heard one the user does not speak, ask once more with one they do."""
    if len(spoken) < 2:
        return transcribe(audio, key, url, model, "".join(spoken), hint, timeout=timeout)
    reported = []
    text = transcribe(audio, key, url, model, "", hint, timeout=timeout, report=reported.append)
    language = better(reported[0], spoken) if reported else None
    if language:
        try:
            return transcribe(audio, key, url, model, language, hint, timeout=timeout)
        except ProviderError:
            pass  # Words in an unexpected language are better than none.
    return text


def process_request(audio, settings, speech_key, cleanup_key, snapshot, realtime_text=None, backup_key="", spares=()):
    """A spoken request to Notype itself. Returns (raw, action); nothing is inserted or sent."""
    raw = dictionary.apply((realtime_text or speech_to_text(audio, settings, speech_key, backup_key=backup_key, spares=spares)).strip(), settings.vocabulary)
    try:
        return raw, assistant.decide(raw, settings, cleanup_key, snapshot) if raw else None
    except ProviderError as error:
        raise PipelineFailure(str(error), raw) from None


def process_audio(audio, settings, speech_key, cleanup_key, snapshot, preference, apps=(), realtime_text=None,
                  typewriter=False, backup_key="", spares=(), draft=None):
    raw = realtime_text if realtime_text else speech_to_text(audio, settings, speech_key, backup_key=backup_key, spares=spares)
    if typewriter and not (settings.edit_mode and snapshot.selected):
        pieces = compose(raw, settings, cleanup_key)
        return Result("\n\n".join(block_text(piece) for piece in pieces), raw, snapshot, pieces=pieces)
    if draft and realtime_text and (written := draft.finish(raw, snapshot)):
        return written
    return process_text(raw, settings, cleanup_key, snapshot, preference, apps, spares)


def chosen_level(settings, snapshot, preference):
    return (settings.place_levels.get(snapshot.place) or settings.cleanup_level if preference == "Global"
            else OLD_LEVELS.get(preference, preference))


def process_text(raw, settings, key, snapshot, preference, apps=(), spares=(), before=""):
    """before is the end of the text this one follows, when a long dictation is written in parts."""
    level = chosen_level(settings, snapshot, preference)
    edit = settings.edit_mode and bool(snapshot.selected)
    text = dictionary.apply(raw.strip(), settings.vocabulary)
    files = [] if edit else list(snapshot.files)
    text = filenames.apply(text, files)
    submit = False
    route = None
    warning = ""
    if not edit:
        text, submit = split_submit(text, settings.press_enter)
        macro = macro_text(text, settings.macros)
        if macro is not None:
            return Result(macro, raw, snapshot, original_field=settings.original_field, submit=submit)
        if settings.voice_routing:
            route = route_transcript(text, apps)
            if route:
                text = route.text
                if route.terminal:
                    level = "None"
                elif preference == "Global":
                    level = settings.cleanup_level  # The text is not for the app the user is in.
    held = {}
    if not edit:
        text, held = hold_snippets(text, settings.macros, route.terminal if route else snapshot.terminal)
    spoken = "" if edit else fill_snippets(text, held)
    if text and (edit or level != "None" or settings.language):
        nearby = "" if route else snapshot.nearby
        if snapshot.summary and not route:
            try:
                nearby = snapshot.summary.result(timeout=CONTEXT_WAIT) or nearby
            except StillWaiting:
                pass  # Context is a spelling aid; it never holds up the text.
            except ProviderError as error:
                warning = f"Screenshot context unavailable: {error} "
        elif snapshot.image and not route:
            try:
                nearby = summarize_context(snapshot.image, nearby, key, settings.cleanup_url,
                                           settings.context_model, settings.context_prompt)
            except ProviderError as error:
                warning = f"Screenshot context unavailable: {error} "
        matched = settings.match_tone and not route
        arguments = dict(vocabulary="\n".join(dictionary.terms(settings.vocabulary)[-VOCABULARY_SENT:]), context=nearby,
                         language=settings.language, custom_prompt=settings.prompt,
                         selection=snapshot.selected if edit else "", exact=level == "None", level=level,
                         instruction_guard=settings.instruction_guard, about=settings.about.strip(),
                         roman=settings.roman_script,
                         tone=tone(snapshot.place, settings.styles) if matched else "", ai=matched and snapshot.place == "ai",
                         # Lists need line breaks, which terminals run as commands and Unicode typing cannot send.
                         smart_format=settings.smart_format and not snapshot.terminal and not route
                         and settings.insertion_method != "Unicode typing", **({"before": before} if before else {}))
        if arguments["ai"] and settings.strong_prompts and not before and level != "None" and wants_strong_prompt(text):
            arguments["strong"] = True
        models = [settings.cleanup_model]
        if settings.fallback_model.strip() and settings.fallback_model != settings.cleanup_model:
            models.append(settings.fallback_model)
        choices = [(settings.cleanup_url, model, key) for model in (*models, *groq_spares(settings))]
        choices += [(spare.cleanup_url, spare.cleanup_model, spare.key) for spare in spares]
        last_error = None
        for position, (url, model, secret) in enumerate(choices):
            if position >= len(models) and last_error and not last_error.unavailable:
                break  # The user's own service answered; its refusal is no reason to ask everyone else.
            if len(choices) > 1 and cooling_down(url, model):
                continue
            if model.startswith("gemini"):
                arguments["context"] = ""  # Other people's words on screen stay out of a service that may keep them.
            try:
                try:
                    cleaned = cleanup(text, secret, url, model, **arguments)
                except ProviderError as error:
                    if error.status is not None or not arguments.pop("strong", None):
                        raise
                    cleaned = cleanup(text, secret, url, model, **arguments)  # The rewrite was unusable, so only tidy it up.
                if not edit:
                    cleaned = fill_snippets(filenames.apply(dictionary.apply(cleaned, settings.vocabulary), files), held)
                    if cleaned is None:
                        raise ProviderError("Cleanup lost a snippet.")
                if model != settings.cleanup_model:
                    warning += "Used the fallback cleanup model. "
                return Result(cleaned, raw, snapshot, warning, edit, settings.original_field, route, submit, spoken=spoken,
                              stronger="strong" in arguments)
            except ProviderError as error:
                last_error = error
                remember_rate_limit(url, model, error)
        if edit:
            raise PipelineFailure("Edit failed. Your selected text was left intact.", raw) from None
        warning += f"Cleanup unavailable; raw transcription used. {last_error or 'Models are cooling down.'} "
        return Result(spoken if held else text, raw, snapshot, warning, edit, settings.original_field, route, submit, spoken=spoken,
                      uncleaned=True)
    return Result(spoken if held else text, raw, snapshot, warning, edit, settings.original_field, route, submit, spoken=spoken)

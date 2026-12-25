"""Free services that take over when the user's own are down or over their limit. Each needs its own key first. No Windows calls."""

from dataclasses import dataclass, field

from provider import wav_bytes, completion_request, completion_text, model_options, transcribe

UPLOAD = 12_000_000  # Bytes of audio. Google takes 20 MB in one request, and the audio grows by a third on the way.


@dataclass(frozen=True)
class Service:
    name: str
    key: str = field(repr=False)
    speech_url: str
    speech_model: str
    cleanup_url: str
    cleanup_model: str


def services(account, cloudflare_key, google_key):
    """In the order they are asked. Google comes last because its free service may keep and read what it is sent."""
    found = []
    if account and cloudflare_key:
        base = f"https://api.cloudflare.com/client/v4/accounts/{account}/ai"
        found.append(Service("Cloudflare", cloudflare_key, base, "@cf/openai/whisper-large-v3-turbo", base + "/v1", "@cf/openai/gpt-oss-20b"))
    if google_key:
        base = "https://generativelanguage.googleapis.com/v1beta/openai"
        found.append(Service("Google", google_key, base, "gemini-3.5-flash-lite", base, "gemini-3.5-flash-lite"))
    return tuple(found)


def check(service):
    """Send one second of silence and one word, so a wrong key or a changed service shows now. Raises ProviderError."""
    transcribe(wav_bytes(bytes(32000), 16000), service.key, service.speech_url, service.speech_model, timeout=20)
    completion_text(completion_request({"model": service.cleanup_model, **model_options(service.cleanup_model),
                                        "messages": [{"role": "user", "content": "Reply with the word ready."}]},
                                       service.key, service.cleanup_url))

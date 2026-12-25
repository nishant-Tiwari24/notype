"""Words shown while they are spoken. They are only a picture: the text that is inserted still comes from the recording. No Windows calls."""

import base64
import json
import queue
import threading
from urllib.parse import urlencode

from realtime import Resampler

RATE = 16000
GOOGLE = "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"


class Google:
    model = "gemini-transcribe-live-1"

    def __init__(self, service, languages):
        self.url, self.header = GOOGLE, ["x-goog-api-key: " + service.key]
        self.setup = {"setup": {"model": "models/" + self.model, "generationConfig": {"responseModalities": ["TEXT"]},
                                "inputAudioTranscription": {"languageCodes": list(languages)}}}

    def send(self, socket, pcm):
        socket.send(json.dumps({"realtimeInput": {"audio": {"data": base64.b64encode(pcm).decode("ascii"),
                                                            "mimeType": f"audio/pcm;rate={RATE}"}}}))

    def read(self, event):
        """The words in an event, and whether they are settled. None when it has no words."""
        content = event.get("serverContent") or {}
        for name, settled in (("inputTranscription", True), ("interimInputTranscription", False)):
            if text := (content.get(name) or {}).get("text"):
                return text, settled
        return None


class Cloudflare:
    model = "@cf/deepgram/nova-3"
    setup = None

    def __init__(self, service, languages):
        options = dict(encoding="linear16", sample_rate=RATE, interim_results="true", punctuate="true", smart_format="true",
                       language=languages[0] if len(languages) == 1 else "multi")
        self.url = f"wss://{service.speech_url.partition('://')[2]}/run/{self.model}?{urlencode(options)}"
        self.header = ["Authorization: Bearer " + service.key]

    def send(self, socket, pcm):
        socket.send_binary(pcm)

    def read(self, event):
        channel = event.get("channel")
        text = channel["alternatives"][0].get("transcript") if isinstance(channel, dict) and channel.get("alternatives") else ""
        return (text, bool(event.get("is_final"))) if text else None


KINDS = {"Google": Google, "Cloudflare": Cloudflare}


class LiveWords:
    """Sends a recording while it is made and hands every new version of the words to show()."""

    def __init__(self, service, languages, rate, show, allowed=lambda: True):
        self.kind = KINDS[service.name](service, languages)
        self.resampler, self.show, self.allowed = Resampler(rate, RATE), show, allowed
        self.queue = queue.Queue(maxsize=3000)
        self.cancelled = threading.Event()
        self.settled = ""
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def append(self, pcm):
        try:
            self.queue.put_nowait(pcm)
        except queue.Full:
            self.cancelled.set()

    def cancel(self):
        self.cancelled.set()

    def run(self):
        import websocket
        socket = sender = None
        try:
            socket = websocket.create_connection(self.kind.url, header=self.kind.header, timeout=8, redirect_limit=0)
            if self.kind.setup:
                socket.send(json.dumps(self.kind.setup))
                socket.recv()
            if self.cancelled.is_set() or not self.allowed():
                return
            socket.settimeout(.25)
            sender = threading.Thread(target=self.feed, args=(socket,), daemon=True)
            sender.start()
            while not self.cancelled.is_set():
                try:
                    message = socket.recv()
                except websocket.WebSocketTimeoutException:
                    continue
                if not message:
                    break
                event = json.loads(message)
                if found := self.kind.read(event) if isinstance(event, dict) else None:
                    text, settled = found
                    words = " ".join(f"{self.settled} {text}".split())
                    if settled:
                        self.settled = words
                    if not self.cancelled.is_set():
                        self.show(words)
        except Exception:  # Losing the preview must never touch the recording.
            pass
        finally:
            self.cancelled.set()
            if socket:
                try:
                    socket.close(timeout=1)
                except Exception:
                    pass

    def feed(self, socket):
        """A thread of its own, so words that arrive never wait for sound that leaves."""
        waiting = b""
        try:
            while not self.cancelled.is_set():
                try:
                    waiting += self.resampler.convert(self.queue.get(timeout=.25))
                except queue.Empty:
                    continue
                if len(waiting) >= RATE // 5:  # In bytes, so a tenth of a second
                    self.kind.send(socket, waiting)
                    waiting = b""
        except Exception:
            self.cancelled.set()

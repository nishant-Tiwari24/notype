"""Optional OpenAI-compatible streaming transcription with recorded-audio fallback."""

from array import array
import base64
import json
import queue
import threading
import time
from urllib.parse import urlsplit, urlunsplit

from provider import validate_url

OUTPUT_RATE = 24000


def websocket_url(base):
    url = urlsplit(validate_url(base))
    path = url.path.rstrip("/")
    path += "/realtime" if path.endswith("/v1") else "/v1/realtime"
    return urlunsplit(("wss" if url.scheme == "https" else "ws", url.netloc, path,
                       "intent=transcription", ""))


class Resampler:
    def __init__(self, rate, output=OUTPUT_RATE):
        self.rate, self.output = rate, output
        self.pending = array("h")
        self.position = 0

    def convert(self, pcm):
        if self.rate == self.output:
            return pcm
        self.pending.frombytes(pcm)
        result = array("h")
        while self.position // self.output + 1 < len(self.pending):
            index, fraction = divmod(self.position, self.output)
            a, b = self.pending[index:index + 2]
            result.append(int((a * (self.output - fraction) + b * fraction) / self.output))
            self.position += self.rate
        consumed = min(self.position // self.output, len(self.pending) - 1)
        if consumed > 0:
            del self.pending[:consumed]
            self.position -= consumed * self.output
        return result.tobytes()


class RealtimeSession:
    def __init__(self, base_url, key, model, language, rate, partial_callback):
        self.url = websocket_url(base_url)
        self.key = key
        self.model = model
        self.language = language
        self.resampler = Resampler(rate)
        self.callback = partial_callback
        self.queue = queue.Queue(maxsize=1000)
        self.cancelled = threading.Event()
        self.finished = threading.Event()
        self.result = None
        self.segments = []
        self.partial = ""
        self.socket = None
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def append(self, pcm):
        if self.cancelled.is_set() or self.finished.is_set():
            return
        try:
            self.queue.put_nowait(pcm)
        except queue.Full:
            self.cancelled.set()

    def cancel(self):
        self.cancelled.set()

    def final(self):
        if not self.finished.is_set() and not self.cancelled.is_set():
            try:
                self.queue.put(None, timeout=0.5)
            except queue.Full:
                self.cancel()
        if not self.finished.wait(15):
            self.cancel()
        return self.result

    def send(self, event):
        self.socket.send(json.dumps(event))

    def run(self):
        import websocket
        committed = False
        deadline = None
        try:
            headers = ["Authorization: Bearer " + self.key] if self.key else []
            self.socket = websocket.create_connection(self.url, header=headers, timeout=5, redirect_limit=0)
            self.socket.settimeout(0.075)
            transcription = {"model": self.model}
            if self.language:
                transcription["language"] = self.language
            self.send({"type": "session.update", "session": {"type": "transcription", "audio": {"input": {
                "format": {"type": "audio/pcm", "rate": OUTPUT_RATE}, "transcription": transcription,
                "turn_detection": None}}}})
            while not self.cancelled.is_set():
                for _ in range(40):
                    try:
                        chunk = self.queue.get_nowait()
                    except queue.Empty:
                        break
                    if chunk is None:
                        committed = True
                        deadline = time.monotonic() + 10
                        self.send({"type": "input_audio_buffer.commit"})
                        break
                    audio = self.resampler.convert(chunk)
                    if audio:
                        self.send({"type": "input_audio_buffer.append", "audio": base64.b64encode(audio).decode("ascii")})
                if deadline and time.monotonic() > deadline:
                    break
                try:
                    event = json.loads(self.socket.recv())
                except websocket.WebSocketTimeoutException:
                    continue
                except (ValueError, TypeError):
                    break
                event_type = event.get("type") if isinstance(event, dict) else None
                if event_type == "error":
                    break
                if event_type == "conversation.item.input_audio_transcription.delta":
                    self.partial += event.get("delta", "")
                    self.callback(" ".join(self.segments + [self.partial]).strip())
                elif event_type == "conversation.item.input_audio_transcription.completed":
                    transcript = event.get("transcript")
                    if isinstance(transcript, str):
                        self.segments.append(transcript.strip())
                        self.partial = ""
                        self.callback(" ".join(self.segments).strip())
                        if committed:
                            self.result = " ".join(self.segments).strip()
                            break
        except Exception:
            # Audio remains available for the normal file-transcription path.
            pass
        finally:
            if self.socket:
                try:
                    self.socket.close(timeout=1)
                except Exception:
                    pass
            self.finished.set()

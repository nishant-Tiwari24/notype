import json
import queue
import threading
import time
import unittest
from unittest.mock import patch

import websocket

from audio import Capture
from live import LiveWords
from overflow import services
from settings import Settings

CLOUDFLARE, GOOGLE = services("a" * 32, "synthetic-one", "synthetic-two")


class FakeSocket:
    def __init__(self, *events):
        self.sent, self.events, self.closed = [], queue.Queue(), threading.Event()
        for event in events:
            self.events.put(event)

    def send(self, message):
        self.sent.append(json.loads(message))

    def send_binary(self, message):
        self.sent.append(message)

    def recv(self):
        try:
            return json.dumps(self.events.get(timeout=.02))
        except queue.Empty:
            raise websocket.WebSocketTimeoutException()

    def settimeout(self, _):
        pass

    def close(self, **_):
        self.closed.set()


class LiveTests(unittest.TestCase):
    def hear(self, service, *events, languages=("en",), allowed=lambda: True):
        self.socket, shown = FakeSocket(*events), []
        with patch("websocket.create_connection", return_value=self.socket) as connect:
            live = LiveWords(service, languages, 48000, shown.append, allowed)
            live.append(b"\1\0" * 48000)
            deadline = time.monotonic() + 5
            while not self.socket.events.empty() and live.thread.is_alive() and time.monotonic() < deadline:
                time.sleep(.005)
            time.sleep(.05)
            live.cancel()
            live.thread.join(3)
        self.assertTrue(self.socket.closed.is_set())
        self.url, self.header = connect.call_args.args[0], connect.call_args.kwargs["header"]
        return shown

    def test_google_words_grow_and_settle(self):
        def words(name, text):
            return {"serverContent": {name: {"text": text}}}
        shown = self.hear(GOOGLE, {"setupComplete": {}}, words("interimInputTranscription", "The fox"), words("interimInputTranscription", "The box is"),
                          words("inputTranscription", "The box is here."), {"serverContent": {}}, words("interimInputTranscription", " Take it"))
        self.assertEqual(shown, ["The fox", "The box is", "The box is here.", "The box is here. Take it"])
        self.assertNotIn("synthetic", self.url)  # Keys travel in a header, never in an address.
        self.assertEqual(self.socket.sent[1]["realtimeInput"]["audio"]["mimeType"], "audio/pcm;rate=16000")

    def test_cloudflare_words_grow_and_settle(self):
        def words(text, final):
            return {"is_final": final, "channel": {"alternatives": [{"transcript": text}]}}
        shown = self.hear(CLOUDFLARE, words("the box", False), words("The box.", True), words("", True), {"channel": [0, 1]}, words("take", False), languages=("en", "hi"))
        self.assertEqual(shown, ["the box", "The box.", "The box. take"])
        self.assertIn("language=multi", self.url)
        self.assertTrue(30000 < sum(map(len, self.socket.sent)) <= 32000)  # One second, now at 16 kHz

    def test_nothing_is_sent_from_a_protected_field_and_failures_stay_quiet(self):
        self.assertEqual(self.hear(CLOUDFLARE, allowed=lambda: False), [])
        self.assertEqual(self.socket.sent, [])
        with patch("websocket.create_connection", side_effect=OSError("synthetic")):
            live = LiveWords(GOOGLE, (), 16000, self.fail)
            live.thread.join(3)
        self.assertTrue(live.cancelled.is_set())

    def test_it_is_off_until_chosen(self):
        self.assertEqual(Settings().live_words, "Off")
        self.assertIsNone(Capture(None, 16000, 10).live)


if __name__ == "__main__":
    unittest.main()

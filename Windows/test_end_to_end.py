"""The whole path from key release to typed text, over a real local connection that breaks in every way we could think of.

The microphone, the keyboard and other apps are simulated. No words may be lost, and nothing may be typed in the wrong place."""

import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import unittest
from unittest.mock import patch

import app
from settings import Settings
from test_recovery import ELSEWHERE, HERE, SPEECH, Harness

SPOKEN, WRITTEN = "um every word of it", "Every word of it."
SPEECH_PATH, CLEANUP_PATH = "/v1/audio/transcriptions", "/v1/chat/completions"


class Provider(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_POST(self):
        server = self.server
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == SPEECH_PATH:
            server.recordings.append(body)
        if self.path == server.hold:
            server.reached.set()
            server.gate.wait(5)
        answer = {"text": SPOKEN} if self.path == SPEECH_PATH else {"choices": [{"message": {"content": WRITTEN}}]}
        content = json.dumps(answer).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        if self.path == server.kill:  # The provider dies halfway through its answer.
            self.wfile.write(content[:8])
            self.wfile.flush()
            self.connection.shutdown(socket.SHUT_RDWR)
            self.close_connection = True
            return
        self.wfile.write(content)


class EndToEndTests(Harness):
    def setUp(self):
        super().setUp()
        self.server = server = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
        server.recordings, server.kill, server.hold = [], None, None
        server.reached, server.gate = threading.Event(), threading.Event()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.addCleanup(server.gate.set)
        url = f"http://127.0.0.1:{server.server_port}/v1"
        self.app.settings = Settings(transcription_url=url, cleanup_url=url, fallback_model="", voice_profile=False,
                                     learn_corrections=False, alert_sounds=False)

    def brought_back(self):
        """Paste Again must give back every word, once, in the window the user is in."""
        self.server.kill = self.server.hold = None
        self.typed.clear()
        self.app.paste_again()
        self.settle()
        self.assertEqual(self.typed, [(WRITTEN, self.target)])
        self.assertIn(SPEECH, self.server.recordings[-1])

    def test_nothing_goes_wrong(self):
        self.record()
        self.app.finish()
        self.settle()
        self.assertEqual(self.typed, [(WRITTEN, HERE)])

    def test_provider_dies_while_transcribing(self):
        self.server.kill = SPEECH_PATH
        self.record()
        self.app.finish()
        self.settle()
        self.assertEqual(self.typed, [])
        self.brought_back()

    def test_provider_dies_during_cleanup(self):
        self.server.kill = CLEANUP_PATH
        self.record()
        self.app.finish()
        self.settle()
        self.assertEqual(self.typed, [(SPOKEN, HERE)])

    def test_microphone_is_unplugged(self):
        capture = self.record()
        with patch.object(type(capture), "unresponsive", return_value=True):
            self.app.pump()
        self.settle()
        self.assertEqual(self.typed, [(WRITTEN, HERE)])
        self.assertIn(SPEECH, self.server.recordings[-1])
        self.assertTrue(capture.stalled and self.notices())

    def test_escape_at_every_stage(self):
        for stage in ("recording", SPEECH_PATH, CLEANUP_PATH, "inserting"):
            with self.subTest(stage=stage):
                self.typed.clear()
                self.server.reached.clear()
                self.server.gate.clear()
                self.server.hold = stage if stage.startswith("/") else None
                self.record()
                if stage == "inserting":  # The text is ready, but the shortcut keys are still down.
                    with patch.object(app, "modifiers_released", return_value=False):
                        self.app.finish()
                        self.settle()
                elif stage != "recording":
                    self.app.finish()
                    self.assertTrue(self.server.reached.wait(5))
                self.app.messages.put(("cancel", None))
                self.app.poll()
                self.app.hotkey.escape.assert_called_with(False)  # Other apps have Esc back at once.
                self.server.gate.set()
                self.settle()
                for call in self.app.root.after.call_args_list:  # Anything still waiting to insert must give up.
                    if call.args[1:2] == (self.app.insert,):
                        call.args[1](*call.args[2:])
                self.app.root.after.reset_mock()
                self.assertEqual(self.typed, [])
                self.brought_back()

    def test_the_user_switches_windows(self):
        self.server.hold = SPEECH_PATH
        self.record()
        self.app.finish()
        self.assertTrue(self.server.reached.wait(5))
        self.target = ELSEWHERE
        self.server.gate.set()
        self.settle()
        self.assertEqual(self.typed, [])
        self.assertEqual(self.notices()[-1][0], "You switched windows")
        self.brought_back()
        self.assertEqual(self.typed, [(WRITTEN, ELSEWHERE)])  # Only because the user asked for it there.


if __name__ == "__main__":
    unittest.main()

import io
import json
import unittest
import wave
from unittest.mock import patch

from prompts import FORMAT_PROMPT
from provider import BASE_URL, ProviderError, cleanup, completion_text, request_json, transcribe, validate_url, wav_bytes


class ProviderTests(unittest.TestCase):
    def test_characters_that_only_look_normal_become_normal(self):
        import provider
        answer = {"choices": [{"message": {"content": "A user\u2011friendly page for 3\u202fMarch\u200b, \u0915\u094d\u200d\u0937"}}]}
        self.assertEqual(provider.completion_text(answer), "A user-friendly page for 3 March, \u0915\u094d\u200d\u0937")

    def test_a_short_announced_list_is_not_kept_as_sentences(self):
        self.assertIn("Never split one or two sentences, except to write a list.", FORMAT_PROMPT)
        self.assertIn("even when the speaker misnames the number of items", FORMAT_PROMPT)

    def test_wav_format(self):
        pcm = b"\x00\x00\x01\x00"
        with wave.open(io.BytesIO(wav_bytes(pcm, 16000)), "rb") as audio:
            self.assertEqual(audio.getparams()[:4], (1, 2, 16000, 2))
            self.assertEqual(audio.readframes(2), pcm)

    @patch("provider.request_json", return_value={"text": "  Synthetic example.  "})
    def test_transcribe_multipart(self, request):
        self.assertEqual(transcribe(b"synthetic-audio", "test-key"), "Synthetic example.")
        path, key, body, content_type, base_url = request.call_args.args
        boundary = content_type.split("boundary=")[1].encode()
        self.assertEqual(path, "/audio/transcriptions")
        self.assertEqual(key, "test-key")
        self.assertEqual(base_url, BASE_URL)
        self.assertIn(b"whisper-large-v3", body)
        self.assertIn(b"synthetic-audio", body)
        self.assertTrue(body.endswith(b"--" + boundary + b"--\r\n"))

    @patch("provider.request_json", return_value={"choices": [{"message": {"content": "Clean."}}]})
    def test_cleanup(self, request):
        self.assertEqual(cleanup("Um, clean.", "test-key"), "Clean.")
        path, _, body, _, _ = request.call_args.args
        self.assertEqual(path, "/chat/completions")
        self.assertEqual(json.loads(json.loads(body)["messages"][1]["content"])["RAW_TRANSCRIPTION"], "Um, clean.")

    @patch("provider.request_json", return_value={"choices": [{"message": {"content": "Edited."}}]})
    def test_edit_mode_with_custom_provider(self, request):
        self.assertEqual(cleanup("Make it shorter", "", "http://localhost:1234/v1", "local-model",
                                 selection="Synthetic selected text", language="English"), "Edited.")
        path, key, body, _, base_url = request.call_args.args
        self.assertEqual((path, key, base_url), ("/chat/completions", "", "http://localhost:1234/v1"))
        payload = json.loads(body)
        self.assertEqual(payload["model"], "local-model")
        self.assertEqual(json.loads(payload["messages"][1]["content"])["SELECTED_TEXT"], "Synthetic selected text")

    def test_provider_url_policy(self):
        self.assertEqual(validate_url("http://127.0.0.1:8080/v1/"), "http://127.0.0.1:8080/v1")
        with self.assertRaises(ValueError):
            validate_url("http://example.com/v1")
        with self.assertRaises(ValueError):
            validate_url("https://user:secret@example.com/v1")

    @patch("provider.request_json", return_value={})
    def test_invalid_provider_response(self, _):
        with self.assertRaises(ProviderError):
            transcribe(b"audio", "test-key")
        with self.assertRaises(ProviderError):
            cleanup("text", "test-key")

    @patch("provider.exchange", return_value=(
        403, {}, b'{"error":{"code":"permissions_error","message":"private fixture"}}'))
    def test_forbidden_reason_is_sanitized(self, _):
        with self.assertRaises(ProviderError) as raised:
            request_json("/audio/transcriptions", "test-key", b"audio", "audio/wav")
        self.assertIn("Speech transcription", str(raised.exception))
        self.assertIn("selected model is restricted", str(raised.exception))
        self.assertNotIn("private fixture", str(raised.exception))

    def test_think_tag_stripping_and_empty_rejection(self):
        def payload(content):
            return {"choices": [{"message": {"content": content}}]}

        self.assertEqual(
            completion_text(payload("<think>hidden</think> Visible output"), "qwen/qwen3.8-27b"),
            "Visible output",
        )
        self.assertEqual(
            completion_text(payload("<think>one</think>\n<think>two</think>\nResult"), "deepseek-r1"),
            "Result",
        )
        self.assertEqual(
            completion_text(payload("Ordinary output with a later <think> marker"), "qwen/qwen3.8-27b"),
            "Ordinary output with a later <think> marker",
        )
        for empty_reply in ("<think>reasoning only</think>", "<think>unfinished"):
            with self.assertRaises(ProviderError):
                completion_text(payload(empty_reply), "qwen/qwen3.8-27b")


if __name__ == "__main__":
    unittest.main()

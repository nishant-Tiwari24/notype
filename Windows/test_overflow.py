"""Cloudflare and Google take over only when set up, and each gets the request it understands. Invented data, no live service."""

import base64
import json
import unittest
from unittest.mock import patch

from context import Snapshot
import overflow
from pipeline import COOLDOWNS, process_text, speech_to_text
from provider import ProviderError, cleanup, transcribe
from settings import Settings

ACCOUNT = "0123456789abcdef" * 2
AUDIO = b"RIFF" + bytes(60)
LIMITED = ProviderError("limited", 429, 3600)


def said(text, **choice):
    return {"choices": [{"message": {"content": text}, **choice}]}


class OverflowTests(unittest.TestCase):
    def setUp(self):
        COOLDOWNS.clear()
        self.addCleanup(COOLDOWNS.clear)
        self.spares = overflow.services(ACCOUNT, "cloud-key", "google-key")

    def test_nothing_is_added_without_a_key(self):
        self.assertEqual(overflow.services("", "", ""), ())
        self.assertEqual(overflow.services(ACCOUNT, "", ""), ())
        self.assertEqual(overflow.services("", "cloud-key", ""), ())
        self.assertEqual([item.name for item in self.spares], ["Cloudflare", "Google"])
        self.assertNotIn("cloud-key", repr(self.spares))

    def test_speech_moves_down_the_list_and_remembers_who_is_full(self):
        full = {"whisper-large-v3", "whisper-large-v3-turbo"}

        def answer(_audio, key, url, model, *_args, **_options):
            asked.append((key, model))
            if model in full:
                raise LIMITED
            return "heard"
        with patch("pipeline.transcribe", side_effect=answer):
            asked = []
            self.assertEqual(speech_to_text(AUDIO, Settings(), "groq-key", spares=self.spares), "heard")
            self.assertEqual(asked, [("groq-key", "whisper-large-v3"), ("groq-key", "whisper-large-v3-turbo"),
                                     ("cloud-key", "@cf/openai/whisper-large-v3-turbo")])
            asked = []
            speech_to_text(AUDIO, Settings(), "groq-key", spares=self.spares)
            self.assertEqual(asked, [("cloud-key", "@cf/openai/whisper-large-v3-turbo")])  # No time is lost on full services.
            full.add("@cf/openai/whisper-large-v3-turbo")
            asked = []
            speech_to_text(AUDIO, Settings(), "groq-key", spares=self.spares)
            self.assertEqual([key for key, _ in asked], ["cloud-key", "google-key"])

    def test_a_rejected_groq_key_sends_the_recording_nowhere_else(self):
        with patch("pipeline.transcribe", side_effect=ProviderError("rejected", 401)) as ask, self.assertRaises(ProviderError):
            speech_to_text(AUDIO, Settings(), "groq-key", spares=self.spares)
        ask.assert_called_once()

    def test_cleanup_moves_on_only_when_the_users_service_is_full(self):
        nearby = Snapshot(nearby="synthetic words on screen")
        with patch("pipeline.cleanup", side_effect=[LIMITED, LIMITED, LIMITED, LIMITED, "Clean."]) as ask:
            self.assertEqual(process_text("clean", Settings(), "groq-key", nearby, "Global", spares=self.spares).text, "Clean.")
        self.assertEqual([call.args[1] for call in ask.call_args_list], ["groq-key", "groq-key", "groq-key", "cloud-key", "google-key"])
        self.assertEqual(ask.call_args.kwargs["context"], "")  # Text from the screen never goes to Google.
        COOLDOWNS.clear()
        with patch("pipeline.cleanup", side_effect=ProviderError("unusable answer")) as ask:
            self.assertEqual(process_text("clean", Settings(), "groq-key", nearby, "Global", spares=self.spares).text, "clean")
        self.assertEqual([call.args[1] for call in ask.call_args_list], ["groq-key", "groq-key"])

    def test_cloudflare_speech_request_and_answer(self):
        service = self.spares[0]
        answer = {"success": True, "result": {"text": " synthetic words ", "transcription_info": {"language": "en"}}}
        heard = []
        with patch("provider.request_json", return_value=answer) as ask:
            text = transcribe(AUDIO, service.key, service.speech_url, service.speech_model, "en", "Zyntrix", report=heard.append)
        self.assertEqual((text, heard), ("synthetic words", ["en"]))
        path, key, body, kind, base, _ = ask.call_args.args
        self.assertEqual((base + path, key, kind), (
            f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT}/ai/run/@cf/openai/whisper-large-v3-turbo", "cloud-key", "application/json"))
        body = json.loads(body)
        self.assertEqual((base64.b64decode(body["audio"]), body["language"], body["initial_prompt"]), (AUDIO, "en", "Zyntrix"))
        for broken in ({"result": None}, {"result": {}}, []):
            with patch("provider.request_json", return_value=broken), self.assertRaises(ProviderError):
                transcribe(AUDIO, service.key, service.speech_url, service.speech_model)

    def test_google_speech_request_and_silence(self):
        service = self.spares[1]
        with patch("provider.request_json", side_effect=[said("synthetic words"), said("[No speech].")]) as ask:
            ask_google = lambda: transcribe(AUDIO, service.key, service.speech_url, service.speech_model, "hi", "Zyntrix")
            self.assertEqual((ask_google(), ask_google()), ("synthetic words", ""))
        path, key, body, _, base, _ = ask.call_args.args
        self.assertEqual((base + path, key), ("https://generativelanguage.googleapis.com/v1beta/openai/chat/completions", "google-key"))
        words, sound = json.loads(body)["messages"][0]["content"]
        self.assertIn("Zyntrix", words["text"])
        self.assertEqual((base64.b64decode(sound["input_audio"]["data"]), sound["input_audio"]["format"]), (AUDIO, "wav"))

    def test_cloudflare_cleanup_is_not_cut_short(self):
        service = self.spares[0]
        arguments = "synthetic words here", service.key, service.cleanup_url, service.cleanup_model
        with patch("provider.request_json", return_value=said("Synthetic words here.")) as ask:
            self.assertEqual(cleanup(*arguments), "Synthetic words here.")
        self.assertGreaterEqual(json.loads(ask.call_args.args[2])["max_tokens"], 4096)
        with patch("provider.request_json", return_value=said("Synthetic", finish_reason="length")), self.assertRaises(ProviderError):
            cleanup(*arguments)  # Half an answer would lose words.

    def test_check_asks_for_speech_and_cleanup(self):
        with patch("provider.request_json", side_effect=[{"result": {"text": ""}}, said("ready")]) as ask:
            overflow.check(self.spares[0])
        self.assertEqual(ask.call_count, 2)

    def test_account_id_is_checked(self):
        Settings(cloudflare_account=f" {ACCOUNT} ").validate()
        with self.assertRaises(ValueError):
            Settings(cloudflare_account="../../other").validate()


if __name__ == "__main__":
    unittest.main()

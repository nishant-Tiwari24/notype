from concurrent.futures import Future
import unittest
from unittest.mock import patch

from context import Snapshot
import languages
from pipeline import COOLDOWNS, process_text, speech_to_text
from provider import BASE_URL, ProviderError
from routing import RunningApp, hold_snippets, macro_rows, macro_text, route_transcript, rows_to_macros, split_submit
from settings import Settings


class RoutingTests(unittest.TestCase):
    def test_route_to_running_application_and_preserve_terminal_words(self):
        terminal = RunningApp("WindowsTerminal", 12)
        result = route_transcript("Type in terminal, git status", [terminal])
        self.assertEqual((result.text, result.app), ("git status", terminal))
        self.assertTrue(result.terminal)
        self.assertIsNone(route_transcript("Let's discuss this in Terminal", [terminal]))

    def test_route_to_apps_whose_process_name_differs_from_the_spoken_name(self):
        apps = [RunningApp("ms-teams", 1), RunningApp("POWERPNT", 2), RunningApp("sublime_text", 3),
                RunningApp("pycharm64", 4), RunningApp("notepad", 5)]
        for spoken, app in (("Send this to Teams, synthetic update", apps[0]),
                            ("Paste it in PowerPoint: synthetic title", apps[1]),
                            ("Type it in Sublime, synthetic note", apps[2]),
                            ("Write it in PyCharm, synthetic comment", apps[3]),
                            ("Type it in Notepad, synthetic line", apps[4])):
            self.assertEqual(route_transcript(spoken, apps).app, app, spoken)
        self.assertIsNone(route_transcript("Send this to Te, synthetic update", apps))
        self.assertIsNone(route_transcript("Type it in Notes, synthetic line", apps))

    def test_trailing_command_needs_its_own_clause(self):
        slack, terminal = RunningApp("slack", 1), RunningApp("WindowsTerminal", 2)
        apps = [slack, terminal]
        for said, text, app in (("Running late, sorry! Send it to Slack.", "Running late, sorry!", slack),
                                ("git status, type it in the terminal.", "git status", terminal),
                                ("Standup moved to eleven; send it to Slack.", "Standup moved to eleven", slack),
                                ("npm run dev then type it in the terminal", "npm run dev", terminal)):
            result = route_transcript(said, apps)
            self.assertEqual((result.text, result.app), (text, app), said)
        for said in ("I'll send it to Slack.", "Please don't paste this in Slack.",
                     "Don't type it in the terminal.", "Let me know before you send this to Slack.",
                     "I need to send it to Slack.", "If you want, I can paste it in Slack."):
            self.assertIsNone(route_transcript(said, apps), said)

    def test_snippets_inside_a_sentence_are_exact_and_never_sent(self):
        macros = "my address => 12 Synthetic Lane\\nZyntrix\nmy address book => the blue folder"
        settings = Settings(macros=macros, fallback_model="")
        spoken = "um send it to My address, and look in my address book"
        filled = "12 Synthetic Lane\nZyntrix"
        with patch("pipeline.cleanup", return_value="Send it to \u27e61\u27e7 and look in \u27e62\u27e7.") as clean:
            result = process_text(spoken, settings, "key", Snapshot(), "Global")
        self.assertEqual(result.text, f"Send it to {filled} and look in the blue folder.")
        self.assertNotIn("Synthetic", str(clean.call_args))
        self.assertEqual(result.spoken, f"um send it to {filled}, and look in the blue folder")
        for broken in ("Send it.", "Send it to \u27e61\u27e7 \u27e61\u27e7 \u27e62\u27e7."):  # A lost marker falls back to the spoken words.
            with patch("pipeline.cleanup", return_value=broken):
                self.assertEqual(process_text(spoken, settings, "key", Snapshot(), "Global").text, result.spoken)
        self.assertEqual(hold_snippets("my addresses", macros)[1], {})
        with patch("pipeline.cleanup", side_effect=ProviderError("synthetic outage")):  # A line break would run a command here.
            result = process_text(spoken, settings, "key", Snapshot(terminal=True), "Global")
        self.assertEqual(result.text, "um send it to My address, and look in the blue folder")

    def test_snippets_are_stored_as_older_versions_expect(self):
        rows = [("sign off", "Best,\nWren"), ("notes folder", "C:\\notes\\new")]
        stored = rows_to_macros(rows)
        self.assertTrue(stored.startswith("sign off => Best,\\nWren\n"))
        self.assertEqual(list(macro_rows(stored)), rows)
        for bad in ([("a => b", "x")], [("a", "")], [("a", "x"), ("A!", "y")]):
            with self.assertRaises(ValueError):
                rows_to_macros(bad)

    def test_a_language_the_user_does_not_speak_is_asked_for_again_once(self):
        settings = Settings(languages="en, hi")
        for reported, retried in (("English", None), ("hindi", None), ("urdu", "hi"), ("Welsh", "hi"), (None, None)):
            languages.USED.clear()
            languages.USED["hi"] = 3
            calls = []

            def transcribe(_audio, _key, _url, _model, language, _hint, timeout, report=None):
                calls.append(language)
                if report:
                    report(reported)
                return "words " + language
            with patch("pipeline.transcribe", side_effect=transcribe):
                text = speech_to_text(b"RIFF" + bytes(60), settings, "key")
            self.assertEqual((calls, text), (["", retried], f"words {retried}") if retried else ([""], "words "), reported)
        with patch("pipeline.transcribe", return_value="words") as transcribe:
            speech_to_text(b"RIFF" + bytes(60), Settings(languages="hi"), "key")
        self.assertEqual((transcribe.call_count, transcribe.call_args.args[4]), (1, "hi"))

    def test_a_failed_second_try_keeps_the_first_words(self):
        def transcribe(*arguments, timeout, report=None):
            if arguments[4]:
                raise ProviderError("synthetic outage")
            report("Welsh")
            return "words"
        with patch("pipeline.transcribe", side_effect=transcribe):
            self.assertEqual(speech_to_text(b"RIFF" + bytes(60), Settings(languages="en,hi"), "key"), "words")

    def test_google_and_macros(self):
        self.assertTrue(route_transcript("Search green apples on Google", []).google)
        self.assertEqual(macro_text("My address!", "my address => Synthetic street"), "Synthetic street")
        self.assertEqual(split_submit("synthetic command, press enter", True), ("synthetic command", True))
        self.assertEqual(split_submit("press enter", False), ("press enter", False))


class PipelineTests(unittest.TestCase):
    @patch("pipeline.cleanup", side_effect=[ProviderError("failed"), "Clean text"])
    def test_fallback(self, cleanup):
        result = process_text("raw text", Settings(fallback_model="fallback"), "test", Snapshot(), "Global")
        self.assertEqual(result.text, "Clean text")
        self.assertEqual(cleanup.call_args.args[3], "fallback")

    @patch("pipeline.cleanup", side_effect=ProviderError("failed"))
    def test_edit_failure_does_not_return_instruction_as_replacement(self, _):
        with self.assertRaises(ProviderError):
            process_text("make shorter", Settings(edit_mode=True), "test", Snapshot(selected="Synthetic"), "Global")

    @patch("pipeline.cleanup", return_value="Clean")
    def test_smart_format_is_off_where_line_breaks_are_unsafe(self, cleanup):
        for settings, snapshot, expected in ((Settings(), Snapshot(), True), (Settings(), Snapshot(terminal=True), False),
                                             (Settings(insertion_method="Unicode typing"), Snapshot(), False)):
            process_text("raw text", settings, "test", snapshot, "Global")
            self.assertIs(cleanup.call_args.kwargs["smart_format"], expected)

    @patch("pipeline.CONTEXT_WAIT", 0)
    @patch("pipeline.cleanup", return_value="Clean")
    def test_unfinished_screenshot_summary_never_delays_text(self, cleanup):
        summary = Future()
        process_text("raw text", Settings(), "test", Snapshot(nearby="near", image="x", summary=summary), "Global")
        self.assertEqual(cleanup.call_args.kwargs["context"], "near")
        summary.set_result("summary")
        process_text("raw text", Settings(), "test", Snapshot(nearby="near", image="x", summary=summary), "Global")
        self.assertEqual(cleanup.call_args.kwargs["context"], "summary")

    @patch("pipeline.cleanup")
    def test_macro_does_not_call_cleanup(self, cleanup):
        result = process_text("my signature", Settings(macros="my signature => Synthetic"), "test", Snapshot(), "Global")
        self.assertEqual(result.text, "Synthetic")
        cleanup.assert_not_called()

    @patch("pipeline.cleanup", side_effect=[ProviderError("limited", 429, 60), "Fallback one", "Fallback two"])
    def test_rate_limit_cooldown_uses_fallback_for_next_run(self, cleanup):
        settings = Settings(cleanup_model="synthetic-primary", fallback_model="synthetic-backup")
        try:
            self.assertEqual(process_text("test", settings, "key", Snapshot(), "Global").text, "Fallback one")
            self.assertEqual(process_text("test again", settings, "key", Snapshot(), "Global").text, "Fallback two")
            self.assertEqual([call.args[3] for call in cleanup.call_args_list],
                             ["synthetic-primary", "synthetic-backup", "synthetic-backup"])
        finally:
            COOLDOWNS.clear()

    def test_groqs_third_model_cleans_when_both_chosen_ones_are_used_up(self):
        limited = ProviderError("limited", 429, 3600)
        self.addCleanup(COOLDOWNS.clear)
        settings = Settings(cleanup_model="openai/gpt-oss-120b")
        with patch("pipeline.cleanup", side_effect=[limited, limited, "First", "Second"]) as cleanup:
            self.assertEqual([process_text("test", settings, "key", Snapshot(), "Global").text for _ in range(2)], ["First", "Second"])
        self.assertEqual([call.args[1:4] for call in cleanup.call_args_list][2:], [("key", BASE_URL, "openai/gpt-oss-20b")] * 2)
        COOLDOWNS.clear()
        # Never with another service, without a fallback, or after an answer that was refused rather than limited.
        for other, error in ((dict(cleanup_url="http://localhost:1/v1"), limited), (dict(fallback_model=""), limited), ({}, ProviderError("unusable"))):
            with patch("pipeline.cleanup", side_effect=error) as cleanup:
                result = process_text("test", Settings(cleanup_model="openai/gpt-oss-120b", **other), "key", Snapshot(), "Global")
            self.assertTrue(result.uncleaned)
            self.assertNotIn("openai/gpt-oss-20b", [call.args[3] for call in cleanup.call_args_list])
            COOLDOWNS.clear()

    def test_the_other_groq_model_takes_over_at_the_daily_limit(self):
        limited = ProviderError("limited", 429, 3600)
        self.addCleanup(COOLDOWNS.clear)
        with patch("pipeline.transcribe", side_effect=[limited, "first", "second"]) as transcribe:
            self.assertEqual([speech_to_text(b"RIFF" + bytes(60), Settings(), "key") for _ in range(2)], ["first", "second"])
        self.assertEqual([call.args[1:4:2] for call in transcribe.call_args_list],
                         [("key", "whisper-large-v3"), ("key", "whisper-large-v3-turbo"), ("key", "whisper-large-v3-turbo")])
        COOLDOWNS.clear()
        with patch("pipeline.transcribe", side_effect=limited) as transcribe, self.assertRaises(ProviderError):
            speech_to_text(b"RIFF" + bytes(60), Settings(transcription_url="http://localhost:1/v1"), "key")
        transcribe.assert_called_once()  # Another service gets nothing it was not asked for.

    @patch("provider.request_json",
           side_effect=[
               {"choices": [{"message": {"content": "<think>only reasoning</think>"}}]},
               {"choices": [{"message": {"content": "Clean fallback."}}]},
           ])
    def test_think_only_primary_triggers_fallback(self, _request):
        settings = Settings(cleanup_model="qwen/qwen3.8-27b", fallback_model="synthetic-backup")
        result = process_text("short synthetic text", settings, "key", Snapshot(), "Global")
        self.assertEqual(result.text, "Clean fallback.")
        self.assertIn("fallback", result.warning.lower())


if __name__ == "__main__":
    unittest.main()

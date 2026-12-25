import unittest
from unittest.mock import patch

import assistant
import context
from context import Snapshot
from pipeline import process_request, process_text
from prompts import AI_PROMPT, SPEECH_PROMPT, STYLES, TONES, tone
from provider import ProviderError, cleanup
from routing import place
from settings import Settings
from transcript import distrust_empty, drops_details, executed_instruction
from voice_profile import names
from windows_input import get_shortcuts


def reply(text):
    return {"choices": [{"message": {"content": text}}]}


class WrongWindowTests(unittest.TestCase):
    def strayed(self, original, target, title="Inbox", identity=(1,)):
        with patch.object(context, "focused_target", return_value=target), \
                patch.object(context, "window_metadata", return_value=("app", title)), \
                patch.object(context, "capture", return_value=Snapshot(target, identity)):
            return context.strayed(original)

    def test_another_window_is_never_typed_into(self):
        self.assertTrue(self.strayed(Snapshot((1, 2), (1,), title="Inbox"), (9, 2)))

    def test_same_window_is_accepted(self):
        self.assertFalse(self.strayed(Snapshot((1, 2), (1,), title="Inbox"), (1, 3)))

    def test_another_conversation_needs_a_new_title_and_a_new_field(self):
        original = Snapshot((1, 2), (1,), title="Inbox")
        self.assertTrue(self.strayed(original, (1, 2), "Other chat", (2,)))
        self.assertFalse(self.strayed(original, (1, 2), "(1) Inbox", (1,)))
        self.assertFalse(self.strayed(original, (1, 2), "Inbox", (2,)))

    def test_unknown_starting_window_keeps_the_old_behavior(self):
        self.assertFalse(self.strayed(Snapshot(), (9, 2)))


class SpeechAndToneTests(unittest.TestCase):
    def sent(self, **arguments):
        with patch("provider.completion_request", return_value=reply("Fine.")) as request:
            cleanup("fine", "key", **arguments)
        messages = request.call_args.args[0]["messages"]
        return messages[0]["content"], messages[1]["content"]

    def test_changes_of_mind_and_tone_reach_the_model(self):
        prompt, _ = self.sent(tone=tone("personal", {}))
        self.assertIn(SPEECH_PROMPT.strip(), prompt)
        self.assertIn(TONES["personal"], prompt)

    def test_custom_prompts_are_not_extended_with_the_built_in_rules(self):
        self.assertNotIn(SPEECH_PROMPT.strip(), self.sent(custom_prompt="Only fix commas.")[0])

    def test_about_you_is_sent_only_when_filled_in(self):
        self.assertNotIn("ABOUT_SPEAKER", "".join(self.sent()))
        self.assertIn("Works on Zyntrix", self.sent(about="Works on Zyntrix")[1])

    def test_taking_everything_back_is_not_a_failure(self):
        spoken = "please tell the whole team that the meeting on friday has been moved to monday scratch that"
        self.assertFalse(distrust_empty(spoken))
        self.assertFalse(distrust_empty(spoken.replace("scratch that", "scratched that")))  # As speech models often hear it
        self.assertTrue(distrust_empty(spoken.removesuffix(" scratch that")))
        self.assertFalse(executed_instruction("write the long report about budgets and hiring scratch that lunch at noon",
                                              "Lunch at noon."))

    def test_places(self):
        for process, title, kind in (
            ("Slack", "", "work"), ("Discord", "", "personal"), ("Code", "main.py", "code"), ("claude", "", "ai"), ("notepad", "x", "other"),
            ("chrome", "Inbox - Gmail - Google Chrome", "email"), ("chrome", "WhatsApp - Google Chrome", "personal"),
            ("chrome", "Trip plan - Claude - Google Chrome", "ai"), ("firefox", "ChatGPT — Mozilla Firefox", "ai"),
            ("msedge", "Slack bot idea - Claude - Personal - Microsoft\u200b Edge", "ai"),
            ("chrome", "Claude: news - wren@example.com - Gmail - Google Chrome", "email"),
            ("chrome", "Why Claude Monet painted lilies - Google Chrome", "other"),
        ):
            self.assertEqual(place(process, title), kind, (process, title))

    def test_the_users_own_groups_win(self):
        groups = {"Notepad": "email", "zyntrix desk": "work", "Discord": "work", "chrome": "personal"}
        self.assertEqual([place("notepad", "x", groups), place("Discord", "", groups), place("chrome", "Tickets - Zyntrix Desk", groups),
                          place("chrome", "News", groups), place("chrome", "Inbox - Gmail", groups)],
                         ["email", "work", "work", "personal", "email"])

    def test_each_place_uses_its_own_style_and_strength(self):
        settings = Settings(styles={"email": "Formal", "work": "short and warm"}, place_levels={"email": "High", "code": "None"})
        for kind, wanted, level in (("email", STYLES["Formal"], "High"), ("work", "short and warm", "Light"), ("other", "", "Light")):
            with patch("pipeline.cleanup", return_value="Hi") as clean:
                process_text("hi", settings, "key", Snapshot(place=kind), "Global")
            self.assertIn(wanted, clean.call_args.kwargs["tone"])
            self.assertEqual((clean.call_args.kwargs["level"], bool(clean.call_args.kwargs["tone"])), (level, bool(wanted)))
        with patch("pipeline.cleanup") as clean:
            process_text("hi", settings, "key", Snapshot(place="code"), "Global")
            clean.assert_not_called()

    def test_prompts_for_ai_apps_keep_every_condition(self):
        spoken = ("I need a script that reads a csv file and it should skip empty rows and don't use pandas and handle 10,000 lines "
                  "and print the total for each customer")
        good = ("I need a script that reads a CSV file.\n- Skip empty rows.\n- Don't use pandas.\n- Handle 10000 lines.\n"
                "- Print the total for each customer.")
        self.assertFalse(drops_details(spoken, good))
        for bad in (good.replace("10000 lines", "many lines"), good.replace("Don't use", "Use"), "Skip rows without pandas, 10000 lines."):
            self.assertTrue(drops_details(spoken, bad), bad)
        # A limit may change its form: "skip" and "skips" are the same condition.
        self.assertFalse(drops_details(spoken, "Write a script that reads a CSV file, skips empty rows, doesn’t use pandas, handles 10000 lines "
                                               "and prints the total for each customer."))
        self.assertFalse(drops_details("round the total to 2 decimals", "Round the total to two decimals."))
        self.assertTrue(drops_details("round the total to 2 decimals", "Round the total to three decimals."))
        with patch("provider.completion_request", return_value=reply("Write a CSV script.")) as request:
            result = process_text(spoken, Settings(cleanup_level="High", fallback_model="", strong_prompts=False), "key", Snapshot(place="ai"), "Global")
        self.assertEqual(result.text, spoken)
        prompt = request.call_args.args[0]["messages"][0]["content"]
        self.assertGreater(prompt.index(AI_PROMPT.strip()), prompt.index("Cleanup strength: High"))
        self.assertIn("already clean and punctuated", prompt)  # Speech models punctuate, and such text used to stay one paragraph.

    def test_tone_can_be_turned_off(self):
        for wanted, expected in ((True, TONES["work"]), (False, "")):
            with patch("pipeline.cleanup", return_value="Hi") as clean:
                process_text("hi", Settings(match_tone=wanted), "key", Snapshot(place="work"), "Global")
            self.assertEqual(clean.call_args.kwargs["tone"], expected)

    def test_strength_reaches_the_model_and_none_makes_no_request(self):
        self.assertNotIn("Cleanup strength", self.sent()[0])
        for level in ("Medium", "High"):
            self.assertIn(f"Cleanup strength: {level}", self.sent(level=level)[0])
            self.assertEqual("must be clearly shorter" in self.sent(level=level)[0], level == "High")
        for language, calls in (("", 0), ("Spanish", 1)):
            with patch("pipeline.cleanup", return_value="hola") as clean:
                process_text("um hi", Settings(cleanup_level="None", language=language), "key", Snapshot(), "Global")
            self.assertEqual(clean.call_count, calls)

    def test_a_shortcut_overrides_the_strength(self):
        for preference, level in (("High", "High"), ("Global", "Medium"), ("Cleanup", "Light")):
            with patch("pipeline.cleanup", return_value="Hi") as clean:
                process_text("hi", Settings(cleanup_level="Medium"), "key", Snapshot(), preference)
            self.assertEqual(clean.call_args.kwargs["level"], level)

    def test_an_answered_question_is_refused_at_high(self):
        spoken = "what is the capital of synthetica"
        with patch("provider.completion_request", return_value=reply("The capital of Synthetica is Zyntrix.")):
            result = process_text(spoken, Settings(cleanup_level="High", fallback_model=""), "key", Snapshot(), "Global")
        self.assertEqual(result.text, spoken)

    def test_names_ignore_sentence_starts_and_days(self):
        self.assertEqual(dict(names("Dinner with Wrenlow on Friday. Wrenlow likes Zyntrix, Juniper and Marlow Street.")),
                         {"Wrenlow": 1, "Zyntrix": 1, "Juniper": 1, "Marlow Street": 1})


class AssistantTests(unittest.TestCase):
    def test_actions(self):
        self.assertEqual(assistant.parse('```{"action":"write","text":"On my way."}```'), assistant.Action("write", "On my way."))
        self.assertEqual(assistant.parse('{"action":"find","query":"budget"}').text, "budget")

    def test_anything_unexpected_is_refused(self):
        for bad in ("Sure!", '{"action":"send","text":"x"}', '{"action":"write","text":""}', '{"action":"write","text":5}', "[]"):
            with self.assertRaises(ProviderError):
                assistant.parse(bad)

    def test_selection_is_material_and_the_request_is_separate(self):
        with patch("assistant.completion_request", return_value=reply('{"action":"write","text":"Late."}')) as request, \
                patch("pipeline.speech_to_text", return_value="reply that I'll be late"):
            raw, action = process_request(b"", Settings(), "key", "key", Snapshot(selected="Where are you?"))
        self.assertEqual((raw, action.text), ("reply that I'll be late", "Late."))
        self.assertIn('"SELECTED_TEXT": "Where are you?"', request.call_args.args[0]["messages"][1]["content"])

    def test_ask_shortcut_must_be_distinct(self):
        self.assertIn("ask", get_shortcuts(Settings()))
        self.assertIn("undo", get_shortcuts(Settings()))
        with self.assertRaises(ValueError):
            get_shortcuts(Settings(ask=Settings().hold))


if __name__ == "__main__":
    unittest.main()

"""A loosely spoken request to an AI becomes a strong prompt, and nothing the speaker asked for may be lost or made up."""

import json
import unittest
from unittest.mock import patch

from context import Snapshot
from pipeline import COOLDOWNS, process_text
from settings import Settings
from transcript import drop_invented_figures, wants_strong_prompt, weakens_prompt

ASKED = "write a python script that sorts my recipes by name and don't delete anything"
STRONG = "Write a Python script that sorts my recipes by name.\n\n- Do not delete anything.\n- Show what changed at the end."


def said(text):
    return {"choices": [{"message": {"content": text}}]}


class StrongPromptTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(COOLDOWNS.clear)

    def write(self, answers, text=ASKED, place="ai", **settings):
        with patch("provider.request_json", side_effect=[said(answer) for answer in answers]) as ask:
            result = process_text(text, Settings(**settings), "key", Snapshot(place=place), "Global")
        return result, [json.loads(call.args[2])["messages"][0]["content"] for call in ask.call_args_list]

    def test_a_task_in_an_ai_app_is_made_stronger(self):
        result, (rules,) = self.write([STRONG])
        self.assertEqual((result.text, result.spoken), (STRONG, ASKED))  # Undo brings back the spoken words.
        self.assertIn("the prompt an expert would write", rules)
        self.assertNotIn("Make the minimum edits", rules)

    def test_a_request_much_like_an_example_in_the_rules_stays_strong(self):
        asked = "fix the login bug it like logs people out after a minute don't touch the database"
        strong = ("Find and fix the login bug that logs people out after about a minute.\n\n- Find the cause before changing anything, and tell me what it was.\n"
                  "- Do not touch the database.")
        result, _ = self.write([strong], asked)
        self.assertEqual((result.text, result.stronger), (strong, True))
        copied, _ = self.write([strong, "Water my plants each morning, but not the cactus."], "um water my plants each morning but not the cactus")
        self.assertFalse(copied.stronger)

    def test_other_apps_replies_and_the_switch_keep_the_spoken_words(self):
        for change in ({"place": "email"}, {"strong_prompts": False}, {"text": "no the first version was better go back to that one"}):
            _, (rules,) = self.write([change.get("text", ASKED)], **change)
            self.assertNotIn("the prompt an expert would write", rules)

    def test_replies_are_told_from_tasks(self):
        for reply in ("yes do that", "why did it fail this time around", "um yeah the second one looks a lot better",
                      "you removed the button I asked for please", "fix it"):
            self.assertFalse(wants_strong_prompt(reply), reply)
        for task in (ASKED, "make me a landing page for my bakery", "can you check why the build fails on windows"):
            self.assertTrue(wants_strong_prompt(task), task)

    def test_a_rewrite_that_loses_or_answers_the_request_is_not_used(self):
        for bad in ("Write a script.", "Sure, here is the script you wanted.", "import os\nfor name in sorted(os.listdir()):\n    print(name)",
                    STRONG + " padding" * 200):
            self.assertTrue(weakens_prompt(ASKED, bad), bad[:40])
            result, rules = self.write([bad, "Write a Python script that sorts my recipes by name. Don't delete anything."])
            self.assertTrue(result.text.startswith("Write a Python script"))
            self.assertNotIn("the prompt an expert would write", rules[1])  # The second try is a plain cleanup.
        self.assertFalse(weakens_prompt(ASKED, STRONG))

    def test_numbers_nobody_said_are_left_out(self):
        written = "Plan a party for 12 children.\n\n- Suit ages 5 to 9.\n- Keep it to 2 hours."
        self.assertEqual(drop_invented_figures("plan a party for twelve children it lasts 2 hours", written),
                         "Plan a party for 12 children.\n\n- Keep it to 2 hours.")


if __name__ == "__main__":
    unittest.main()

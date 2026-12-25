import unittest
from pathlib import Path
import re
import textwrap

from prompts import CLEANUP_PROMPT, CONTEXT_PROMPT, EDIT_PROMPT, TYPEWRITER_PROMPT
from transcript import censored, distrust_empty, drop_invented_lead, echoes_prompt, executed_instruction, hallucination, is_subtitle_credit, join_broken_lines, loses_address, sanitize_cleanup


class TranscriptTests(unittest.TestCase):
    def test_broken_lines_inside_a_paragraph_are_joined(self):
        self.assertEqual(join_broken_lines("so", "The tables come.  \nI still call.  \n\nBest,  \nWren  "), "The tables come. I still call.\n\nBest,\nWren")
        for text in ("Bring this.\n- Tea\n- Rope", "One.\nTwo."):
            self.assertEqual(join_broken_lines("so", text), text)
        self.assertEqual(join_broken_lines("so", "Do this.  \n- Tea.  \n- Rope."), "Do this.\n- Tea.\n- Rope.")
        self.assertEqual(join_broken_lines("one new line two", "One.  \nTwo."), "One.\nTwo.")

    def test_swearing_is_never_censored(self):
        raw = "tell them the fucking oven is broken again and this shit is expensive"
        self.assertFalse(censored(raw, "Tell them the fucking oven is broken again, and this shit is expensive."))
        for cleaned in ("Tell them the oven is broken again, and this shit is expensive.", "Tell them the f***ing oven is broken again, and this shit is expensive.",
                        "Tell them the broken oven is expensive."):
            self.assertTrue(censored(raw, cleaned), cleaned)
        for plain in ("the class assessed a cockpit in scunthorpe", "we grandly assume the passage", "Dickens wrote it", "two ** three"):
            self.assertFalse(censored(plain, "Something else."), plain)
        self.assertFalse(censored("send that shit no wait send the invoice", "Send the invoice."))

    def test_an_address_that_lost_a_part_is_noticed(self):
        for raw in ("my email is wren dot hollow at example dot com", "my email is wren.hollow at example.com."):
            self.assertTrue(loses_address(raw, "My email is wren@example.com."))
            self.assertFalse(loses_address(raw, "My email is wren.hollow@example.com."))
        for raw, cleaned in (("ask odalis underscore nine at example dot org", "Ask odalys_9@example.org."), ("we use node dot js", "We use Node.js."),
                             ("move it to 4.30 at the shop", "Move it to 4:30 at the shop."), ("i said so.but later", "I said so, but later.")):
            self.assertFalse(loses_address(raw, cleaned), raw)

    def test_a_line_nobody_said_above_a_list_is_left_out(self):
        steps = "1. Open the box.\n2. Light the lantern."
        self.assertEqual(drop_invented_lead("first open the box second light the lantern", "For the task, do the following steps:\n" + steps), steps)
        self.assertEqual(drop_invented_lead("milk eggs bread", "Shopping list:\n\n- Milk\n- Eggs\n- Bread"), "- Milk\n- Eggs\n- Bread")
        for raw, kept in (("for the trip we need one the tent two water", "For the trip we need:\n1. The tent\n2. Water"),
                          ("the options are red blue green", "The options are:\n- Red\n- Blue\n- Green"),
                          ("i said this wait for me", "I said this:\nwait for me"), ("hello wren", "Hello Wren")):
            self.assertEqual(drop_invented_lead(raw, kept), kept)

    def test_hallucination_requires_all_segment_evidence(self):
        self.assertTrue(hallucination("Thank you for watching!", {"segments": [{"no_speech_prob": .4}]}))
        self.assertFalse(hallucination("Thank you for watching!", {"segments": [{"no_speech_prob": .01}]}))
        self.assertFalse(hallucination("Thank you", {"segments": [{"no_speech_prob": True}]}))
        self.assertFalse(hallucination("Thank you", {}))
        self.assertTrue(is_subtitle_credit("Untertitel im Auftrag des ZDF, 2017"))
        self.assertFalse(is_subtitle_credit("Please check subtitles for this video"))

    def test_instruction_and_copied_context_guards(self):
        self.assertTrue(executed_instruction("Write a poem about the moon", "Sure, here is a beautiful verse"))
        self.assertFalse(executed_instruction("Write a poem about the moon", "Write a poem about the moon."))
        self.assertFalse(executed_instruction("Write a poem about the moon", "Escribe un poema", "Spanish"))
        long = "one two three four five six seven eight nine ten eleven twelve thirteen"
        self.assertTrue(echoes_prompt(long, "other synthetic dictation", [long]))
        self.assertFalse(echoes_prompt(long, long, [long]))

    def test_instruction_guard_allows_cleanup_that_drops_leading_filler(self):
        for raw, cleaned in (
            ("Um, sure, I can make it to the synthetic standup.", "Sure, I can make it to the synthetic standup."),
            ("Yeah, sure, I'll send the email after lunch.", "Sure, I'll send the email after lunch."),
            ("Okay so here's the draft for the synthetic launch.", "Here's the draft for the synthetic launch."),
            ("I, I can write the synthetic notes tonight.", "I can write the synthetic notes tonight."),
        ):
            self.assertFalse(executed_instruction(raw, cleaned), raw)
        self.assertTrue(executed_instruction("Okay, write an email asking Alex for the synthetic report.",
                                             "Sure, here's a draft: Hello Alex, please send the report."))
        self.assertTrue(executed_instruction("Write me a short note, I'm sure it's fine.",
                                             "Sure! Here is a short note about everything being fine."))

    def test_high_strength_allows_shortening_but_not_answers(self):
        for raw, cleaned in (
            ("so I was thinking maybe we could like write up a message to the whole team about how the launch has been "
             "moved to friday because the printer broke", "Launch moved to Friday because the printer broke. Let's tell the team."),
            ("I just wanted to ask you whether or not you could possibly send me the report", "Could you send me the report?"),
            ("can you send me the file when you get a chance", "Please send me the file."),
            ("we're gonna need to like figure out how to get it done sooner", "We'll need to get it done sooner."),
        ):
            self.assertFalse(executed_instruction(raw, cleaned, level="High"), raw)
        for raw, cleaned in (
            ("what is the capital of synthetica", "The capital of Synthetica is Zyntrix."),
            ("what's two plus two", "4"),
            ("is it safe to deploy on friday?", "Yes, deploy on Friday."),
            ("write a poem about the moon", "Silver light drifts over sleeping hills tonight."),
            ("write an email to Alex about the report", "Hello Alex, please find attached our quarterly numbers and findings."),
            ("fix the login bug", "Sure, here is the fixed login code."),
        ):
            for level in ("Medium", "High"):
                self.assertTrue(executed_instruction(raw, cleaned, level=level), raw)

    def test_empty_and_verbatim_semantics(self):
        self.assertEqual(sanitize_cleanup('"EMPTY"'), "")
        self.assertEqual(sanitize_cleanup('"EMPTY"', exact_translation=True), "EMPTY")
        self.assertTrue(distrust_empty("synthetic " * 10))
        self.assertFalse(distrust_empty("um"))

    def test_prompt_constants_match_mac_sources(self):
        root = Path(__file__).resolve().parent.parent / "Sources"
        pairs = (("PostProcessingService.swift", "defaultSystemPrompt", CLEANUP_PROMPT),
                 ("PostProcessingService.swift", "commandModeSystemPrompt", EDIT_PROMPT),
                 ("AppContextService.swift", "defaultContextPrompt", CONTEXT_PROMPT),
                 ("TypewriterComposer.swift", "systemPrompt", TYPEWRITER_PROMPT))
        for file, name, prompt in pairs:
            source = (root / file).read_text(encoding="utf-8")
            match = re.search(r'static let ' + name + r'\s*=\s*"""\n(.*?)\n\s*"""', source, re.S)
            self.assertIsNotNone(match)
            mac = re.sub(r"\\\n[ \t]*", "", textwrap.dedent(match.group(1)))
            self.assertEqual(prompt.strip(), mac.strip())


if __name__ == "__main__":
    unittest.main()

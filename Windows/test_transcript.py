import unittest
from pathlib import Path
import re
import textwrap

from prompts import CLEANUP_PROMPT, CONTEXT_PROMPT, EDIT_PROMPT, TYPEWRITER_PROMPT
from transcript import distrust_empty, echoes_prompt, executed_instruction, hallucination, is_subtitle_credit, sanitize_cleanup


class TranscriptTests(unittest.TestCase):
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

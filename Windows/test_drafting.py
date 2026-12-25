"""Long dictations are written while the speaker goes on. Invented words, simulated services."""

import time
import unittest
from unittest.mock import patch

from context import Snapshot
from drafting import Draft, join
from pipeline import COOLDOWNS, Result, process_audio
import provider
from provider import ProviderError
from settings import Settings

ONE = "um the garden behind the hall needs new soil before spring " * 3 + "comes."
TWO = "The old fence um should be painted green by Wren and Odalys before the open day " * 2 + "starts."
END = "That is all"


class DraftTests(unittest.TestCase):
    def setUp(self):
        for store in (COOLDOWNS, provider.LEFT):
            store.clear()
            self.addCleanup(store.clear)

    def draft(self, settings=None, snapshot=Snapshot(), preference="Global", spares=()):
        draft = Draft(settings or Settings(), "key", preference, spares, lambda: snapshot)
        self.addCleanup(draft.cancel)
        return draft

    def test_the_parts_arrive_in_order_and_each_is_cleaned_once(self):
        def clean(text, *_args, **options):
            asked.append((text, options.get("before", "")))
            return text.replace("um ", "").strip()
        asked = []
        with patch("pipeline.cleanup", side_effect=clean):
            draft = self.draft()
            draft.add(ONE)
            draft.blocks[0][1].result(5)
            draft.add(TWO)
            result = draft.finish(f"{ONE} {TWO} {END}", Snapshot())
        self.assertEqual(result.text, f"{ONE} {TWO} {END}".replace("um ", ""))
        self.assertEqual(result.spoken, f"{ONE} {TWO} {END}")
        self.assertEqual(sorted(text for text, _ in asked), sorted([ONE, TWO, END]))
        self.assertTrue(dict(asked)[TWO] and ONE.replace("um ", "").endswith(dict(asked)[TWO]))

    def test_only_the_end_is_waited_for(self):
        def clean(text, *_args, **_options):
            time.sleep(.01 * len(text.split()))  # Longer texts take longer to write.
            return text
        with patch("pipeline.cleanup", side_effect=clean):
            draft = self.draft()
            for part in (ONE, TWO):
                draft.add(part)
            [future.result(5) for _, future in draft.blocks]
            started = time.perf_counter()
            self.assertIsNotNone(draft.finish(f"{ONE} {TWO} {END}", Snapshot()))
            self.assertLess(time.perf_counter() - started, .2)  # The whole text would take more than .6 seconds.

    def test_an_unfinished_sentence_waits_for_its_end(self):
        with patch("pipeline.cleanup", side_effect=lambda text, *_args, **_options: text):
            draft = self.draft()
            draft.add(ONE + " And then the")
            self.assertEqual(draft.blocks[0][0], ONE)
            self.assertEqual(draft.finish(ONE + " And then the gate.", Snapshot()).text, ONE + " And then the gate.")

    def test_taking_something_back_cleans_everything_together(self):
        for text in (f"{ONE} Scratch that. {TWO}", f"{ONE} No wait, the shed."):
            with patch("pipeline.cleanup", side_effect=lambda text, *_args, **_options: text):
                draft = self.draft()
                draft.add(ONE)
                draft.add(text[len(ONE):])
                self.assertIsNone(draft.finish(text, Snapshot()))

    def test_whole_text_is_cleaned_when_a_part_failed_or_does_not_match(self):
        with patch("pipeline.cleanup", side_effect=ProviderError("synthetic outage")):
            draft = self.draft()
            draft.add(ONE)
            self.assertIsNone(draft.finish(f"{ONE} {END}", Snapshot()))
        with patch("pipeline.cleanup", side_effect=lambda text, *_args, **_options: text):
            draft = self.draft()
            draft.add(ONE)
            self.assertIsNone(draft.finish("Another transcript altogether.", Snapshot()))

    def test_edits_strong_shortening_and_a_low_allowance_are_left_to_the_end(self):
        provider.LEFT[Settings().cleanup_url, "/chat/completions"] = 3
        cases = [self.draft()]
        provider.LEFT.clear()
        cases += [self.draft(preference="High"), self.draft(preference="None"),
                  self.draft(Settings(edit_mode=True), Snapshot(selected="chosen words")), self.draft(snapshot=Snapshot(password=True)),
                  self.draft(snapshot=Snapshot(place="ai"))]
        provider.LEFT[Settings().cleanup_url, "/chat/completions"] = 3
        with patch("pipeline.cleanup") as cleanup:
            cases[0].add(ONE)
            provider.LEFT.clear()
            for draft in cases[1:]:
                draft.add(ONE)
        cleanup.assert_not_called()

    def test_lists_and_paragraphs_join_naturally(self):
        self.assertEqual(join(["Bring:\n- a tent", "- a torch", "See you there."]), "Bring:\n- a tent\n- a torch\n\nSee you there.")
        self.assertEqual(join(["One.", "", "Two."]), "One. Two.")

    def test_the_pipeline_uses_the_draft_and_falls_back(self):
        class Fake:
            def __init__(self, result):
                self.finish = lambda *_: result
        ready = Result("Written.", "written", Snapshot())
        with patch("pipeline.cleanup", return_value="Whole.") as cleanup:
            arguments = b"", Settings(), "key", "key", Snapshot(), "Global", (), "written"
            self.assertEqual(process_audio(*arguments, draft=Fake(ready)).text, "Written.")
            cleanup.assert_not_called()
            self.assertEqual(process_audio(*arguments, draft=Fake(None)).text, "Whole.")


if __name__ == "__main__":
    unittest.main()

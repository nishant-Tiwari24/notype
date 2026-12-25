"""Calls are noticed from the programs that use the microphone. Invented window titles."""

import unittest

from calls import ENDED, STARTED, Watch, calling, microphone_users


class CallTests(unittest.TestCase):
    def test_calling_apps_and_pages_are_told_from_other_microphone_use(self):
        for users, titles, expected in (
                (["zoom.exe"], [], "Zoom"), (["msteams_8wekyb3d8bbwe"], [], "Teams"), (["obs64.exe", "discord.exe"], [], "Discord"),
                (["chrome.exe"], ["Meet - abc-defg-hij - Google Chrome"], "Google Meet"), (["chrome.exe"], ["Meet – Weekly plan"], "Google Meet"),
                (["msedge.exe"], ["Chat | Microsoft Teams"], "Teams"),
                (["chrome.exe"], ["ChatGPT - Google Chrome"], ""), (["chrome.exe"], ["How to meet people - Google Search"], ""),
                (["notype-windows.exe"], ["Meet - abc-defg-hij"], ""), (["game.exe"], [], ""), ([], ["Zoom Meeting"], "")):
            self.assertEqual(calling(users, titles), expected, (users, titles))

    def watch(self, *seen):
        """seen: (seconds, users, titles) looked at every second."""
        watch, now, events = Watch(), 0, []
        for seconds, users, titles in seen:
            for _ in range(seconds):
                now += 1
                if event := watch.look(users, titles, now):
                    events.append((event, now))
        return events

    def test_a_call_starts_and_ends_once(self):
        self.assertEqual([event for event, _ in self.watch((5, [], []), (60, ["zoom.exe"], []), (60, [], []))], [STARTED, ENDED])

    def test_short_use_and_short_gaps_mean_nothing(self):
        self.assertEqual(self.watch((2, ["zoom.exe"], []), (30, [], [])), [])
        events = self.watch((20, ["zoom.exe"], []), (6, [], []), (20, ["zoom.exe"], []))
        self.assertEqual([event for event, _ in events], [STARTED])

    def test_looking_at_another_tab_does_not_end_the_call(self):
        meet = ["Meet - abc-defg-hij"]
        self.assertEqual([event for event, _ in self.watch((10, ["chrome.exe"], meet), (90, ["chrome.exe"], ["Recipes"]), (20, [], meet))], [STARTED, ENDED])

    def test_windows_can_be_asked_and_names_are_file_names(self):
        import os
        import sys
        from pathlib import Path
        import comtypes  # noqa: F401 - prepares COM on this thread
        from windows_input import program_of
        self.assertIsInstance(microphone_users(), list)
        self.assertIn(program_of(os.getpid()), (Path(sys.executable).name.lower(), "python.exe"))
        self.assertEqual(program_of(0xFFFFFFF0), "")


if __name__ == "__main__":
    unittest.main()

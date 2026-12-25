"""Transitions on a real but synthetic Tk window; nothing takes focus."""

import time
import tkinter as tk
import unittest
from unittest.mock import patch

import theme
from flow import Flow


class FlowTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.window = tk.Toplevel(self.root)
        self.window.overrideredirect(True)  # Never activated when shown.
        self.window.geometry("240x160+0+0")
        self.page = tk.Frame(self.window, background="#336699")
        self.page.pack(fill="both", expand=True)
        self.window.update()
        self.flow = Flow(self.window)
        self.addCleanup(self.root.destroy)
        self.addCleanup(self.flow.finish)

    def settle(self):
        deadline = time.monotonic() + 5
        while self.flow.thread and time.monotonic() < deadline:
            self.root.update()
            time.sleep(.005)
        self.assertIsNone(self.flow.thread)

    def test_change_applies_at_once_and_the_new_page_arrives(self):
        with patch.object(theme, "motion_enabled", return_value=True):
            self.flow.run(self.page, lambda: self.page.configure(background="#993300"))
            self.assertEqual(self.page.cget("background"), "#993300")
            while not self.flow.ready.is_set():
                self.root.update()
            self.assertEqual(self.flow.layers[1].pixels()[:3], b"\x00\x33\x99")
            self.settle()
        self.assertIsNone(self.flow.layers[1].bitmap)  # The pictures are gone.
        self.assertEqual(self.flow.kept, {})  # Nothing without a name is kept.

    def test_a_page_seen_before_arrives_before_it_is_drawn(self):
        blue, red = (lambda: self.page.configure(background="#336699")), (lambda: self.page.configure(background="#993300"))
        seen = []

        def slow():
            """A page that takes long to draw, in new colors."""
            deadline = time.monotonic() + 5
            while self.flow.state[1] < 1 and time.monotonic() < deadline:
                time.sleep(.005)
            seen.append(self.flow.layers[1].pixels()[:3])
            self.page.configure(background="#00cc00")
        with patch.object(theme, "motion_enabled", return_value=True):
            self.flow.run(self.page, red, 1, "blue", "red")
            self.settle()
            self.flow.run(self.page, blue, -1, "red", "blue")
            self.settle()
            self.flow.run(self.page, slow, 1, "blue", "red")
            self.settle()
            self.assertEqual(seen, [b"\x00\x33\x99"])  # Last time's red was complete before slow() had drawn anything.
            self.window.geometry("260x160+0+0")
            self.window.update()
            self.flow.run(self.page, red, 1, "blue", "red")
            self.assertFalse(self.flow.ready.is_set())  # A picture of another size is of no use.
            self.settle()

    def test_interrupting_and_failing_changes_leave_nothing_behind(self):
        def broken():
            raise ValueError("synthetic")
        with patch.object(theme, "motion_enabled", return_value=True):
            self.flow.run(self.page, lambda: None)
            self.flow.run(self.page, lambda: None, -1)
            with self.assertRaises(ValueError):
                self.flow.run(self.page, broken)
            self.settle()

    def test_reduced_motion_changes_immediately(self):
        with patch.object(theme, "motion_enabled", return_value=False):
            self.flow.run(self.page, lambda: self.page.configure(background="#993300"))
        self.assertIsNone(self.flow.thread)
        self.assertEqual(self.flow.layers, [])


if __name__ == "__main__":
    unittest.main()

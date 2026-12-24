"""Motion, waveform, overlay and page navigation behavior with synthetic widgets."""

from types import SimpleNamespace
import time
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import patch

import overlay
import theme
from settings import Settings


class MotionTests(unittest.TestCase):
    def test_silence_is_flat_and_quiet_speech_moves(self):
        self.assertEqual([theme.bar_amplitude(0, 1, index, 3.0) for index in range(9)], [0] * 9)
        self.assertGreater(theme.bar_amplitude(.05, 1, 4, 3.0), .03)
        for level in (float("nan"), -1, 50):
            self.assertTrue(0 <= theme.bar_amplitude(level, 1, 4, 3.0) <= 1)

    def test_spring_settles_and_survives_a_stalled_frame(self):
        spring = overlay.Spring(0, .3, .72)
        for _ in range(120):
            spring.update(1, 1 / 60)
        self.assertAlmostEqual(spring.value, 1, places=2)
        spring.update(0, .5)
        self.assertTrue(-1 < spring.value < 2)


class OverlayTests(unittest.TestCase):
    def setUp(self):
        self.overlay = overlay.RecordingOverlay(None)
        self.addCleanup(self.overlay.close)
        if not self.overlay.handle:
            self.skipTest("No interactive window station")

    def test_every_style_records_processes_and_leaves_without_taking_focus(self):
        foreground = overlay.user32.GetForegroundWindow()
        capture = SimpleNamespace(level=.4, started=time.monotonic() - 65)
        for style in ("Notch", "Pill", "Compact"):
            with self.subTest(style=style), patch.object(theme, "motion_enabled", return_value=False):
                self.overlay.show(None, Settings(overlay_style=style))
                self.overlay.tick(capture)
                self.assertTrue(overlay.user32.IsWindowVisible(self.overlay.handle))
                self.assertEqual(self.overlay.elapsed, 65)
                self.overlay.process()
                self.overlay.tick()
                self.overlay.finish(False, "Not inserted")
                self.overlay.tick()
                self.assertTrue(self.overlay.visible)
                self.overlay.hide()
                self.overlay.tick()
                self.assertFalse(overlay.user32.IsWindowVisible(self.overlay.handle))
        self.assertNotEqual(self.overlay.handle, overlay.user32.GetForegroundWindow())
        self.assertIsNotNone(foreground)

    def test_caption_comes_and_goes_while_recording(self):
        self.overlay.show(None, Settings())
        self.overlay.tick()
        height = self.overlay.height
        self.overlay.say("We can't hear you")
        self.overlay.tick()
        self.assertGreater(self.overlay.height, height)
        self.overlay.say("")
        self.assertEqual((self.overlay.phase, self.overlay.tall), ("recording", self.overlay.base))
        self.overlay.say("Using Synthetic Mic")
        self.overlay.process()
        self.overlay.tick()
        self.assertEqual((self.overlay.caption, self.overlay.tall), ("", self.overlay.base))

    def test_new_recording_replaces_a_leaving_overlay(self):
        self.overlay.show(None, Settings())
        self.overlay.hide()
        self.overlay.show(None, Settings())
        self.assertEqual(self.overlay.phase, "recording")

    def test_the_capsule_becomes_the_tick_without_a_jump(self):
        now = time.monotonic()
        with patch.object(overlay.time, "monotonic", side_effect=lambda: now), patch.object(theme, "motion_enabled", return_value=True):
            self.overlay.show(None, Settings())
            self.overlay.process()
            for _ in range(80):
                now += 1 / 60
                self.overlay.tick()
            places = [self.overlay.slide.value]
            self.assertGreater(abs(places[0]), 2)
            self.overlay.finish()
            for _ in range(36):
                now += 1 / 60
                self.overlay.tick()
                places.append(self.overlay.slide.value)
            self.assertLess(max(abs(b - a) for a, b in zip(places, places[1:])), 2.5)
            self.assertEqual((round(places[-1]), round(self.overlay.melt.value)), (0, 1))
            for _ in range(90):
                now += 1 / 60
                self.overlay.tick()
            self.assertFalse(self.overlay.visible)

    def test_the_live_overlay_moves_while_the_app_is_busy(self):
        frames, tick = [], overlay.RecordingOverlay.tick
        with patch.object(overlay.RecordingOverlay, "tick", lambda self, capture: frames.append(1) or tick(self, capture)):
            live = overlay.LiveOverlay()
            self.addCleanup(live.close)
            live.show(None, Settings())
            live.process()
            time.sleep(.5)  # The interface thread is stuck.
            self.assertGreater(len(frames), 10)
            self.assertTrue(live.visible)
            live.close()
        self.assertFalse(live.thread.is_alive())

    def test_hidden_overlay_ignores_outcomes(self):
        self.overlay.show(None, Settings(show_overlay=False))
        self.overlay.process()
        self.overlay.finish()
        self.overlay.tick()
        self.assertFalse(self.overlay.visible)


class WidgetTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)
        self.root.withdraw()
        theme.apply(self.root)
        patcher = patch.object(theme, "motion_enabled", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_window_fits_the_screen_at_high_scaling(self):
        with patch.object(theme, "scale", 4.0):
            theme.size_window(self.root, (1040, 740), (900, 620))
        self.root.update_idletasks()
        self.assertLessEqual(self.root.minsize()[0], self.root.winfo_screenwidth())
        self.assertLessEqual(self.root.minsize()[1], self.root.winfo_screenheight())

    def test_home_page_waits_until_it_is_tall_enough_to_draw(self):
        hero = theme.Hero(self.root, tk.StringVar(self.root), tk.StringVar(self.root))
        hero.shortcut = ["Ctrl", "Win"]
        for height in (1, 52, 60):
            with patch.object(hero, "winfo_width", return_value=900), patch.object(hero, "winfo_height", return_value=height):
                hero.arrange()
            self.assertFalse(hasattr(hero, "photos"))
        with patch.object(hero, "winfo_width", return_value=900), patch.object(hero, "winfo_height", return_value=300):
            hero.arrange()
        self.assertTrue(hero.photos)

    def test_keys_are_left_out_when_there_is_no_room(self):
        for room in ((-50, 248), (1, 248), (15, 248), (40, 248), (900, 0), (900, -10), (900, 248)):
            for parts in (["Ctrl", "Win"], ["Ctrl", "Shift", "Alt", "Space"]):
                image, _middle, size = theme.keyboard(parts, room)
                self.assertGreater(size, 0, room)
                self.assertGreaterEqual(min(image.size), 1, room)

    def test_hidden_page_gives_up_focus(self):
        pages = theme.Pages(self.root)
        first, second = ttk.Frame(pages), ttk.Frame(pages)
        editor = tk.Text(first)
        pages.add(first, "First", "")
        pages.add(second, "Second", "")
        theme.Navigation(self.root, pages)
        pages.select(first)
        with patch.object(pages, "focus_get", return_value=editor), patch.object(pages.navigation, "take_focus") as focus:
            pages.select(second)
        focus.assert_called_once()
        self.assertEqual((first.winfo_manager(), second.winfo_manager()), ("", "place"))

    def test_grouped_pages_share_one_place_but_arrows_reach_each(self):
        pages = theme.Pages(self.root)
        first, second, third = (ttk.Frame(pages) for _ in range(3))
        pages.add(first, "First")
        pages.add(second, "Second", "Synthetic group")
        pages.add(third, "Third", "Synthetic group")
        row, inner = theme.Navigation(self.root, pages), theme.Navigation(self.root, pages, "Synthetic group")
        self.assertEqual((list(row.entries), list(inner.entries)), (["First", "Synthetic group"], ["Second", "Third"]))
        pages.select(first)
        for page, place in ((second, 1), (third, 1), (first, 0)):
            row.step(1)
            self.assertEqual((pages.current, row.current), (page, place))
        inner.click(SimpleNamespace(x=inner.places[1][0]))
        self.assertIs(pages.current, third)

    def test_the_large_keys_fit_beside_the_words_for_any_shortcut(self):
        self.root.deiconify()
        hero = theme.Hero(self.root, tk.StringVar(value="Synthetic status"), tk.StringVar(value="Synthetic detail"))
        hero.pack(fill="x")
        self.root.geometry("{}x{}".format(*theme.px(900, 400)))
        for hold, toggle in (("Ctrl+Win", "Ctrl+Win+Space"), ("Ctrl+Shift+Alt+Page Down", "Disabled"), ("Disabled", "F9"), ("Disabled", "Disabled")):
            hero.show(hold, toggle, "Disabled")
            self.root.update()
            hero.arrange()
            self.assertGreaterEqual(hero.corner[0], theme.px(38) + hero.photos["ready"].width(), hold)
            for state in ("recording", "processing", "ready"):
                hero.draw(state, .4)
                self.assertEqual(hero.itemcget(hero.words, "image"), str(hero.photos[state]))
        self.assertEqual((hero.verb, hero.hint), ("Tap", ""))

    def test_earlier_words_open_on_a_click_and_copy_from_their_button(self):
        opened, copied = [], []
        self.root.deiconify()
        said = theme.Said(self.root, opened.append, copied.append)
        said.pack(fill="both", expand=True)
        self.root.geometry("{}x{}".format(*theme.px(600, 300)))
        said.fill([(f"Synthetic {number}", "10:00") for number in range(3)])
        self.root.update()
        self.assertEqual(said.others(), [1, 2])  # The newest is shown above the list.
        said.click(SimpleNamespace(x=5, y=said.row + 5))
        self.assertEqual((opened, said.others()), ([2], [0, 1]))
        said.click(SimpleNamespace(x=said.winfo_width() - theme.px(30), y=5))
        self.assertEqual((opened, copied), ([2], ["Synthetic 0"]))
        said.step(0)
        said.step(1)
        said.take(said.chosen)
        self.assertEqual(copied[-1], "Synthetic 1")
        said.fill(())
        said.click(SimpleNamespace(x=5, y=5))
        self.assertEqual(opened, [2])

    def test_an_empty_list_or_text_explains_itself_until_it_is_filled(self):
        self.root.deiconify()
        for widget, first in ((theme.text(self.root, 2, empty="Synthetic note"), "1.0"), (theme.listbox(self.root, 2, "Synthetic note"), 0)):
            widget.master.pack()
            note = next(child for child in widget.master.winfo_children() if child.winfo_class() == "Label")
            for change, shown in ((lambda: None, True), (lambda: widget.insert(first, "Synthetic"), False),
                                  (lambda: widget.delete(first, "end"), True), (lambda: widget.insert(first, "Again"), False)):
                change()
                self.root.update()
                self.assertEqual(bool(note.winfo_manager()), shown, widget.winfo_class())

    def test_switch_and_row_click_change_the_setting(self):
        card, variable = theme.Card(self.root), tk.BooleanVar(value=False)
        card.switch("Synthetic setting", variable, "Synthetic hint")
        row = card.rows[0]
        row.top, row.bottom = 0, 40
        card.click(SimpleNamespace(y=10))
        self.assertTrue(variable.get())
        self.assertEqual(row.control.position, 8)
        card.destroy()
        variable.set(False)


if __name__ == "__main__":
    unittest.main()

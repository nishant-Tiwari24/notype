"""Page transitions that stay smooth while Tk is still drawing the next page.

Click-through windows cover the content with a picture of it. Windows' compositor fades and moves that picture out and
the finished new page in, paced by a background thread, so neither slow drawing nor the animation ever holds up
dictation. Pictures stay in memory and are dropped when the transition ends.
"""

import ctypes as ct
from ctypes import wintypes as wt
import threading
import time

from PIL import Image

from overlay import BitmapHeader, BitmapInfo, Blend, gdi32, user32
import theme

LEAVE, ARRIVE, SETTLE = .11, .28, .25  # Seconds to fade out, to flow in, and at most to wait for a page that keeps changing.
GROUND = tuple(bytes.fromhex(theme.PAGE[1:]))[::-1] + (255,)
dwmapi = ct.WinDLL("dwmapi")
gdi32.BitBlt.argtypes = [wt.HDC] + [ct.c_int] * 4 + [wt.HDC, ct.c_int, ct.c_int, wt.DWORD]
user32.GetDCEx.argtypes = [wt.HWND, wt.HANDLE, wt.DWORD]
user32.GetDCEx.restype = wt.HDC
user32.ShowWindow.argtypes = [wt.HWND, ct.c_int]


class Layer:
    """One click-through window showing a picture, with a page-colored margin to slide through."""

    def __init__(self, owner):
        # Layered, never activating, absent from the taskbar, and transparent to the mouse.
        self.handle = user32.CreateWindowExW(0x080800A0, "Static", None, 0x80000000, 0, 0, 1, 1, owner, None, None, None)
        self.dc = self.bitmap = self.previous = None
        if not self.handle:
            raise OSError("The transition window is unavailable.")

    def resize(self, size, margin):
        self.release()
        self.size, self.margin = size, margin
        self.full = size[0], size[1] + 2 * margin
        self.dc, self.bits = gdi32.CreateCompatibleDC(None), ct.c_void_p()
        info = BitmapInfo(header=BitmapHeader(size=ct.sizeof(BitmapHeader), width=self.full[0], height=-self.full[1],
                                              planes=1, bits=32))
        self.bitmap = gdi32.CreateDIBSection(self.dc, ct.byref(info), 0, ct.byref(self.bits), None, 0)
        if not self.dc or not self.bitmap:
            self.release()
            raise OSError("No drawing surface is available.")
        self.previous = gdi32.SelectObject(self.dc, self.bitmap)
        self.write(Image.new("RGBX", self.full, GROUND))

    def write(self, image):
        ct.memmove(self.bits, image.tobytes(), self.full[0] * self.full[1] * 4)

    def pixels(self):
        gdi32.GdiFlush()
        row = self.size[0] * 4
        return ct.string_at(self.bits.value + self.margin * row, self.size[1] * row)

    def capture(self, area):
        """Copy what a widget and its children currently show."""
        handle = area.winfo_id()
        screen = user32.GetDCEx(handle, None, 2)  # DCX_CACHE: include child windows.
        try:
            if not gdi32.BitBlt(self.dc, 0, self.margin, *self.size, screen, 0, 0, 0x00CC0020):  # SRCCOPY
                raise OSError("The page could not be copied.")
        finally:
            user32.ReleaseDC(handle, screen)

    def show(self, place, offset, opacity):
        blend = Blend(0, 0, round(255 * opacity), 0)
        user32.UpdateLayeredWindow(self.handle, None, ct.byref(wt.POINT(*place)), ct.byref(wt.SIZE(*self.size)), self.dc,
                                   ct.byref(wt.POINT(0, self.margin - round(offset))), 0, ct.byref(blend), 2)

    def release(self):
        if self.previous:
            gdi32.SelectObject(self.dc, self.previous)
        if self.bitmap:
            gdi32.DeleteObject(self.bitmap)
        if self.dc:
            gdi32.DeleteDC(self.dc)
        self.dc = self.bitmap = self.previous = None


class Flow:
    """Runs transitions inside one top-level window."""

    def __init__(self, window):
        self.window = window
        self.layers = []  # Paper, the page leaving, the page arriving.
        self.area = self.thread = None
        self.stopped, self.ready = threading.Event(), threading.Event()
        self.state = (0, 1, 0, 0)  # Offset and opacity of the leaving page, then of the arriving one.
        self.frames = 0

    def run(self, area, change, direction=1):
        """Apply change() to area, flowing up (1) or down (-1) into the result."""
        size, travel = (area.winfo_width(), area.winfo_height()), theme.px(30)
        if not theme.motion_enabled() or not area.winfo_viewable() or min(size) < 2:
            self.finish()
            change()
            return
        try:
            midway = self.picture() if self.thread and self.area is area and self.layers[0].size == size else None
            self.stop()
            if not self.layers:
                owner = theme.user32.GetAncestor(self.window.winfo_id(), 2)
                for _ in range(3):  # Each window owns the next, which fixes their order.
                    self.layers.append(Layer(owner))
                    owner = self.layers[-1].handle
            self.area, self.place = area, (area.winfo_rootx(), area.winfo_rooty())
            paper, old, new = self.layers
            for layer in (old, new, paper):
                layer.resize(size, travel)
            if midway:
                old.write(midway)
            else:
                old.capture(area)
            for layer, opacity in ((old, 1), (new, 0), (paper, 1)):  # The old page first, so the paper never flashes.
                layer.show(self.place, 0, opacity)
                user32.ShowWindow(layer.handle, 8)  # SW_SHOWNA
        except OSError:
            self.finish()
            change()
            return
        self.stopped, self.ready, self.state = threading.Event(), threading.Event(), (0, 1, 0, 0)
        self.thread = threading.Thread(target=self.animate, args=(self.stopped, self.ready, travel * direction), daemon=True)
        self.thread.start()
        try:
            change()
            area.update_idletasks()
        finally:
            self.window.after(1, self.window.after_idle, self.arrive, self.stopped, None, time.perf_counter())

    def picture(self):
        """The current mix of both pages, so an interrupted transition continues from what is on screen."""
        state = self.state
        frame = Image.new("RGBX", self.layers[0].full, GROUND)
        for layer, offset, opacity in zip(self.layers[1:], state[::2], state[1::2]):
            moved = Image.new("RGBX", layer.full, GROUND)
            moved.paste(Image.frombytes("RGBX", layer.size, layer.pixels()), (0, layer.margin + round(offset)))
            frame = Image.blend(frame, moved, opacity)
        return frame

    def arrive(self, stopped, before, start):
        """Copy the new page once it has stopped changing, hand it to the animation, then watch for the end."""
        if stopped is not self.stopped or stopped.is_set():
            return
        try:
            self.layers[2].capture(self.area)
            pixels = self.layers[2].pixels()
        except (OSError, theme.tk.TclError):
            self.finish()
            return
        painting = user32.GetQueueStatus(0x20) >> 16  # QS_PAINT: some widgets have not been drawn yet.
        if (painting or pixels != before) and time.perf_counter() - start < SETTLE:
            self.window.after(1, self.window.after_idle, self.arrive, stopped, pixels, start)
            return
        self.ready.set()
        self.watch(stopped)

    def watch(self, stopped):
        if stopped is not self.stopped or stopped.is_set():
            return
        try:
            still = (self.area.winfo_viewable() and (self.area.winfo_rootx(), self.area.winfo_rooty()) == self.place
                     and (self.area.winfo_width(), self.area.winfo_height()) == self.layers[0].size)
            if still:
                self.layers[2].capture(self.area)  # Late or moving parts of the page stay live as it arrives.
        except (OSError, theme.tk.TclError):
            still = False
        if still and self.thread.is_alive():
            self.window.after(10, self.watch, stopped)
        else:
            self.finish()

    def animate(self, stopped, ready, travel):
        start, arrived, self.frames = time.perf_counter(), None, 0
        while not stopped.is_set():
            now = time.perf_counter()
            if arrived is None and ready.is_set():
                arrived = max(now, start + LEAVE / 2)
            leaving = theme.ease(min(1, (now - start) / LEAVE))
            arriving = theme.ease(min(1, max(0, now - arrived) / ARRIVE)) if arrived else 0
            # Keep half of the old page until the new one is drawn, so there is never an empty sheet.
            state = (-.4 * travel * leaving, (1 - leaving / 2) * (1 - arriving), travel * (1 - arriving), arriving)
            for layer, last, position in zip(self.layers[1:], (self.state[:2], self.state[2:]), (state[:2], state[2:])):
                if position != last:  # Leave the graphics system to Tk while nothing moves.
                    layer.show(self.place, *position)
            self.state = state
            self.frames += 1
            if arriving == 1 or now - start > 3:
                return
            dwmapi.DwmFlush()  # Wait for the next screen refresh.

    def stop(self):
        self.stopped.set()
        if self.thread:
            self.thread.join()
            self.thread = None

    def finish(self):
        self.stop()
        for layer in self.layers:
            user32.ShowWindow(layer.handle, 0)
            layer.release()

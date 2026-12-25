"""Page changes that answer at once, although Tk needs a moment to draw the next page.

Click-through windows cover the content with a picture of it. A page seen before arrives immediately as the picture kept
from last time, and the real page gets ready below it. Windows' compositor does the fading, paced by a background thread,
so slow drawing never holds it up. Kept pictures stay in memory only.
"""

import ctypes as ct
from ctypes import wintypes as wt
import threading
import time
import zlib

from PIL import Image

from overlay import BitmapHeader, BitmapInfo, Blend, gdi32, user32
import theme

ARRIVE = .14  # Seconds to flow in
SETTLE, SETTLE_BELOW = .25, .8  # Seconds at most to wait for a page that keeps changing, in sight and below its picture
GROUND = tuple(bytes.fromhex(theme.PAGE[1:]))[::-1] + (255,)
dwmapi = ct.WinDLL("dwmapi")
gdi32.BitBlt.argtypes = [wt.HDC] + [ct.c_int] * 4 + [wt.HDC, ct.c_int, ct.c_int, wt.DWORD]
user32.GetDCEx.argtypes = [wt.HWND, wt.HANDLE, wt.DWORD]
user32.GetDCEx.restype = wt.HDC
user32.ShowWindow.argtypes = [wt.HWND, ct.c_int]
user32.FillRect.argtypes = [wt.HDC, ct.POINTER(wt.RECT), wt.HANDLE]
gdi32.CreateSolidBrush.restype = wt.HANDLE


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
        brush = gdi32.CreateSolidBrush(GROUND[2] | GROUND[1] << 8 | GROUND[0] << 16)
        user32.FillRect(self.dc, ct.byref(wt.RECT(0, 0, *self.full)), brush)
        gdi32.DeleteObject(wt.HANDLE(brush))
        gdi32.GdiFlush()

    def write(self, pixels):
        ct.memmove(self.bits.value + self.margin * self.size[0] * 4, pixels, self.size[0] * self.size[1] * 4)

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
        self.layers = []  # The page leaving, and the page arriving above it.
        self.area = self.thread = None
        self.stopped, self.ready = threading.Event(), threading.Event()
        self.state = (0, 0)  # Offset and opacity of the arriving page.
        self.frames = 0
        self.kept = {}  # The last picture of each named page: (size, packed pixels)

    def run(self, area, change, direction=1, leaving=None, arriving=None):
        """Apply change() to area, flowing up (1) or down (-1) into the result. Pages with a name are remembered."""
        size = area.winfo_width(), area.winfo_height()
        if not theme.motion_enabled() or not area.winfo_viewable() or min(size) < 2:
            self.finish()
            change()
            return
        try:
            midway = self.picture() if self.thread and self.area is area and self.layers[0].size == size else None
            self.stop()
            if not self.layers:
                owner = theme.user32.GetAncestor(self.window.winfo_id(), 2)
                for _ in range(2):  # Each window owns the next, which fixes their order.
                    self.layers.append(Layer(owner))
                    owner = self.layers[-1].handle
            self.area, self.place = area, (area.winfo_rootx(), area.winfo_rooty())
            old, new = self.layers
            for layer in (old, new):
                layer.resize(size, theme.px(14))
            if midway:
                old.write(midway)
            else:
                old.capture(area)
            self.old = old.pixels()
            kept, picture = self.kept.get(arriving, (None, None))
            known = kept == size
            if known:
                new.write(zlib.decompress(picture))
            for layer, opacity in ((old, 1), (new, 0)):
                layer.show(self.place, 0, opacity)
                user32.ShowWindow(layer.handle, 8)  # SW_SHOWNA
        except OSError:
            self.finish()
            change()
            return
        self.stopped, self.ready, self.state = threading.Event(), threading.Event(), (0, 0)
        if known:
            self.ready.set()
        remember = (leaving, size, self.old) if leaving and not midway else None
        self.thread = threading.Thread(target=self.animate, args=(self.stopped, self.ready, new.margin * direction, remember), daemon=True)
        self.thread.start()
        try:
            change()
            area.update_idletasks()
        finally:
            self.window.after(1, self.window.after_idle, self.arrive, self.stopped, known, None, time.perf_counter())

    def picture(self):
        """The current mix of both pages, so an interrupted transition continues from what is on screen."""
        new, (offset, opacity) = self.layers[1], self.state
        moved = Image.new("RGBX", new.size, GROUND)
        moved.paste(Image.frombytes("RGBX", new.size, new.pixels()), (0, round(offset)))
        return Image.blend(Image.frombytes("RGBX", new.size, self.old), moved, opacity).tobytes()

    def still(self):
        return (self.area.winfo_viewable() and (self.area.winfo_rootx(), self.area.winfo_rooty()) == self.place
                and (self.area.winfo_width(), self.area.winfo_height()) == self.layers[0].size)

    def arrive(self, stopped, known, before, start):
        """Wait until the real page has stopped changing, hand its picture to the animation, then wait for the end."""
        if stopped is not self.stopped or stopped.is_set():
            return
        try:
            still = self.still()
            if still:
                self.layers[0].capture(self.area)  # What this layer shows does not change before its next show.
                pixels = self.layers[0].pixels()
        except (OSError, theme.tk.TclError):
            still = False
        if not still:
            self.finish()
            return
        painting = user32.GetQueueStatus(0x20) >> 16  # QS_PAINT: some widgets have not been drawn yet.
        if (painting or pixels != before) and time.perf_counter() - start < (SETTLE_BELOW if known else SETTLE):
            self.window.after(1 if painting else 12, self.window.after_idle, self.arrive, stopped, known, pixels, start)
            return
        self.layers[1].write(pixels)
        self.ready.set()
        self.watch(stopped)

    def watch(self, stopped):
        if stopped is not self.stopped or stopped.is_set():
            return
        try:
            still = self.still()
        except theme.tk.TclError:
            still = False
        if still and self.state[1] < 1 and self.thread.is_alive():
            self.window.after(8, self.watch, stopped)
        else:
            self.finish()

    def animate(self, stopped, ready, travel, remember):
        self.frames = 0
        if ready.wait(3):
            start = time.perf_counter()
            while not stopped.is_set() and self.state[1] < 1:
                progress = theme.ease(min(1, (time.perf_counter() - start) / ARRIVE))
                self.layers[1].show(self.place, travel * (1 - progress), progress)
                self.state = travel * (1 - progress), progress
                self.frames += 1
                dwmapi.DwmFlush()  # Wait for the next screen refresh.
        if remember:
            name, size, pixels = remember
            self.kept[name] = size, zlib.compress(pixels, 1)

    def stop(self):
        self.stopped.set()
        self.ready.set()
        if self.thread:
            self.thread.join()
            self.thread = None

    def finish(self):
        self.stop()
        for layer in self.layers:
            user32.ShowWindow(layer.handle, 0)
            layer.release()
        self.old = None

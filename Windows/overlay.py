"""Non-activating, click-through Windows recording overlay."""

import ctypes as ct
from ctypes import wintypes as wt
from functools import lru_cache
import math
import os
import queue
import threading
import time

from PIL import Image, ImageColor, ImageDraw, ImageFont

from letters import resource_path
import theme
from theme import bar_amplitude, mix
from windows_input import user32, kernel32

gdi32 = ct.WinDLL("gdi32", use_last_error=True)
WNDPROC = ct.WINFUNCTYPE(ct.c_ssize_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)


class MonitorInfo(ct.Structure):
    _fields_ = [("size", wt.DWORD), ("monitor", wt.RECT), ("work", wt.RECT), ("flags", wt.DWORD)]


class ExtendedMonitorInfo(ct.Structure):
    _fields_ = MonitorInfo._fields_ + [("device", wt.WCHAR * 32)]


class WindowClass(ct.Structure):
    _fields_ = [("style", wt.UINT), ("procedure", WNDPROC), ("class_extra", ct.c_int), ("window_extra", ct.c_int),
                ("instance", wt.HINSTANCE), ("icon", wt.HANDLE), ("cursor", wt.HANDLE), ("brush", wt.HANDLE),
                ("menu", wt.LPCWSTR), ("name", wt.LPCWSTR)]


class BitmapHeader(ct.Structure):
    _fields_ = [("size", wt.DWORD), ("width", wt.LONG), ("height", wt.LONG), ("planes", wt.WORD),
                ("bits", wt.WORD), ("compression", wt.DWORD), ("image_size", wt.DWORD),
                ("x_resolution", wt.LONG), ("y_resolution", wt.LONG), ("colors", wt.DWORD), ("important", wt.DWORD)]


class BitmapInfo(ct.Structure):
    _fields_ = [("header", BitmapHeader), ("colors", wt.DWORD * 1)]


class Blend(ct.Structure):
    _fields_ = [("operation", wt.BYTE), ("flags", wt.BYTE), ("opacity", wt.BYTE), ("alpha_format", wt.BYTE)]


user32.MonitorFromWindow.argtypes = [wt.HWND, wt.DWORD]
user32.MonitorFromWindow.restype = wt.HANDLE
user32.GetMonitorInfoW.argtypes = [wt.HANDLE, ct.POINTER(MonitorInfo)]
user32.GetMonitorInfoW.restype = wt.BOOL
user32.RegisterClassW.argtypes = [ct.POINTER(WindowClass)]
user32.RegisterClassW.restype = wt.ATOM
user32.UnregisterClassW.argtypes = [wt.LPCWSTR, wt.HINSTANCE]
user32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ct.c_int, ct.c_int, ct.c_int, ct.c_int,
                                  wt.HWND, wt.HMENU, wt.HINSTANCE, ct.c_void_p]
user32.CreateWindowExW.restype = wt.HWND
user32.DestroyWindow.argtypes = [wt.HWND]
user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.DefWindowProcW.restype = ct.c_ssize_t
user32.GetDC.argtypes = [wt.HWND]
user32.GetDC.restype = wt.HDC
user32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ct.c_int, ct.c_int, ct.c_int, ct.c_int, wt.UINT]
user32.SetWindowPos.restype = wt.BOOL
user32.UpdateLayeredWindow.argtypes = [wt.HWND, wt.HDC, ct.POINTER(wt.POINT), ct.POINTER(wt.SIZE), wt.HDC,
                                       ct.POINTER(wt.POINT), wt.DWORD, ct.POINTER(Blend), wt.DWORD]
user32.UpdateLayeredWindow.restype = wt.BOOL
gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
gdi32.CreateCompatibleDC.restype = wt.HDC
gdi32.DeleteDC.argtypes = [wt.HDC]
gdi32.CreateDIBSection.argtypes = [wt.HDC, ct.POINTER(BitmapInfo), wt.UINT, ct.POINTER(ct.c_void_p), wt.HANDLE, wt.DWORD]
gdi32.CreateDIBSection.restype = wt.HANDLE
gdi32.SelectObject.argtypes = [wt.HDC, wt.HANDLE]
gdi32.SelectObject.restype = wt.HANDLE
gdi32.DeleteObject.argtypes = [wt.HANDLE]


def monitors():
    available = {}
    callback_type = ct.WINFUNCTYPE(wt.BOOL, wt.HANDLE, wt.HDC, ct.POINTER(wt.RECT), wt.LPARAM)

    @callback_type
    def visit(handle, _dc, _rect, _data):
        info = ExtendedMonitorInfo(size=ct.sizeof(ExtendedMonitorInfo))
        if user32.GetMonitorInfoW(handle, ct.cast(ct.byref(info), ct.POINTER(MonitorInfo))):
            name = info.device.rsplit("\\", 1)[-1].replace("DISPLAY", "Display ")
            available[name] = handle
        return True

    user32.EnumDisplayMonitors.argtypes = [wt.HDC, ct.POINTER(wt.RECT), callback_type, wt.LPARAM]
    user32.EnumDisplayMonitors(None, None, visit, 0)
    return available


class Spring:
    """A damped spring that can be retargeted mid-flight, like SwiftUI's interruptible animations."""

    def __init__(self, value=0.0, response=.28, damping=1.0):
        self.value, self.speed = value, 0.0
        self.stiffness = (2 * math.pi / response) ** 2
        self.friction = 2 * damping * math.sqrt(self.stiffness)

    def update(self, goal, elapsed):
        steps = max(1, math.ceil(elapsed * 240))
        for _ in range(steps):
            self.speed += (self.stiffness * (goal - self.value) - self.friction * self.speed) * elapsed / steps
            self.value += self.speed * elapsed / steps
        return self.value


def scale():
    """Everything on the overlay is drawn a little larger than the app's own controls, so it reads from a distance."""
    return theme.scale * 1.15


def between(first, second, amount):
    return first + (second - first) * amount


@lru_cache(256)
def lettering(text, font, anchor):
    """The drawn words, kept because the same ones are shown for many frames."""
    left, top, right, bottom = font.getbbox(text, anchor=anchor)
    left, top = math.floor(left), math.floor(top)
    mask = Image.new("L", (max(1, math.ceil(right) - left), max(1, math.ceil(bottom) - top)))
    ImageDraw.Draw(mask).text((-left, -top), text, font=font, fill=255, anchor=anchor)
    return mask, left, top


def write(image, x, y, text, font, fill, anchor="mm"):
    mask, left, top = lettering(text, font, anchor)
    image.paste(ImageColor.getrgb(fill), (round(x) + left, round(y) + top), mask)


class RecordingOverlay:
    """Notch: a black tab hanging from the top edge, as on the Mac. Pill and Compact float above the taskbar."""

    WEIGHTS = (.35, .55, .75, .9, 1.0, .9, .75, .55, .35)
    CREAM = "#ffffeb"
    MARGIN = 14
    HOLD = {"done": .8, "error": 1.6, "notice": 3.2}
    NOTICE = 60  # Height with two lines of text
    LINE, WIDE = 19, 300  # Height and greatest width of a line of live words

    def __init__(self, _root):
        self.visible = False
        self.shown = False
        self.ground = None, None  # The shape of the last frame, and its picture
        self.caption = ""
        self.phase = "recording"
        self.width = self.height = 1
        self.x = self.y = 0
        self.instance = kernel32.GetModuleHandleW(None)
        self.name = f"NotypeRecordingOverlay{os.getpid()}_{id(self):x}"
        self.procedure = WNDPROC(self.window_proc)
        window_class = WindowClass(procedure=self.procedure, instance=self.instance, name=self.name)
        self.registered = bool(user32.RegisterClassW(ct.byref(window_class)))
        self.handle = None
        if self.registered:
            # Layered, topmost, transparent to mouse input and never activating.
            styles = 0x00080000 | 0x08000000 | 0x00000080 | 0x00000020 | 0x00000008
            self.handle = user32.CreateWindowExW(styles, self.name, "Notype recording", 0x80000000,
                                                 0, 0, self.width, self.height, None, None, self.instance, None)
        self.sampling = 3 if scale() < 1.5 else 2
        try:
            self.font, self.medium, self.large = (ImageFont.truetype(str(resource_path("Fonts/Figtree.ttf")), round(size * scale() * self.sampling))
                                     for size in (12, 14, 17))
        except OSError:
            self.font = self.medium = self.large = ImageFont.load_default()
        self.notices = []

    @staticmethod
    def window_proc(handle, message, wparam, lparam):
        if message == 0x0084:  # WM_NCHITTEST: ignore hit tests.
            return -1
        if message == 0x0021:  # WM_MOUSEACTIVATE: never take the foreground.
            return 3
        return user32.DefWindowProcW(handle, message, wparam, lparam)

    def notice(self, title, text, target, settings):
        """Show two lines in the user's chosen style, once any dictation on screen has finished."""
        if settings.show_overlay and self.handle:
            self.notices.append((title, text if len(text) <= 32 else text[:31] + "…", target, settings))

    def open_notice(self):
        self.title, self.text, target, settings = self.notices.pop(0)
        self.show(target, settings, "notice")

    def show(self, target, settings, phase="recording"):
        if not settings.show_overlay or not self.handle:
            return
        window = target[0] if target and settings.overlay_display != "Primary display" else None
        monitor = monitors().get(settings.overlay_display) or user32.MonitorFromWindow(window, 1 if window is None else 2)
        info = MonitorInfo(size=ct.sizeof(MonitorInfo))
        if not user32.GetMonitorInfoW(monitor, ct.byref(info)):
            return
        self.notch = settings.overlay_style == "Notch"
        self.timer = settings.show_timer
        self.base = 44 if settings.overlay_style == "Pill" else 32
        self.tall = self.NOTICE if phase == "notice" else self.base
        self.widths = {"recording": (232 if self.timer else 168) if self.base == 44 else (184 if self.timer else 104),
                       "processing": 132 if self.base == 44 else 104, "done": 64, "error": 150}
        self.narrow, self.area = self.widths["recording"], info.work
        if phase == "notice":
            self.widths["notice"] = max(self.breadth(self.font, self.title), self.breadth(self.large, self.text))
        if not self.visible:
            self.present, self.high = Spring(0, .3, .72), Spring(0, .3, .8)
            self.high.value = self.NOTICE if phase == "notice" else self.tall
            self.wide = Spring(self.widths[phase] * .7, .3, .8)
            self.phase = ""
        self.caption, self.problem, self.reading = "", False, False
        self.words, self.born, self.lines, self.widest, self.roll = [], [], 0, 0, Spring(0, .26)
        self.fit()
        self.bars = [Spring(0, .18 + abs(index - 4) * .015, .88) for index in range(9)]
        self.elapsed = 0
        self.message = ""
        self.last = time.monotonic()
        self.visible, self.shown = True, False
        self.enter(phase)

    def breadth(self, font, text):
        return 44 + font.getlength(text) / scale() / self.sampling

    def fit(self):
        """Make the window large enough for every phase, at its place on the screen."""
        self.width = round((max(*self.widths.values(), self.wide.value if self.visible else 0) + 2 * self.MARGIN) * scale())
        self.height = round((max(self.tall, self.high.value) + (1 if self.notch else 2) * self.MARGIN) * scale())
        self.x = (self.area.left + self.area.right - self.width) // 2
        self.y = self.area.top if self.notch else self.area.bottom - self.height - round(4 * scale())

    def say(self, caption, problem=True):
        """Show a line of text below the waveform while recording goes on. An empty line removes it."""
        if not self.visible or self.phase != "recording" or caption == self.caption:
            return
        self.caption, self.caption_color, self.problem = caption, "#f0c6a0" if problem else "#a9c9bd", problem
        self.make_room()

    def live(self, text):
        """Show the words spoken so far below the waveform, in the last two lines. A later version may correct an earlier one."""
        if not self.visible or self.phase != "recording":
            return
        zoom, now = scale() * self.sampling, time.monotonic()
        words, space, lines, end = text.split(), self.medium.getlength(" "), [], 0
        self.born = self.born[:len(words)] + [now] * (len(words) - len(self.born))
        for word, born in zip(words, self.born):
            width = self.medium.getlength(word)
            if not lines or end + width > self.WIDE * zoom:
                lines.append([])
                end = 0
            lines[-1].append((word, end, width, born))
            end += width + space
            self.widest = max(self.widest, end / zoom)
        if len(lines) > max(2, self.lines):  # The older line moves up to make room.
            self.roll.value, self.roll.speed = 1, 0
        self.lines, self.words = len(lines), lines[-2:]
        self.make_room()

    def make_room(self):
        self.reading = bool(self.words) and not (self.caption and self.problem)  # A problem matters more than the words.
        if self.reading:
            self.tall, wanted = self.NOTICE + self.LINE * (len(self.words) - 1), self.widest + 32
        else:
            self.tall, wanted = (self.NOTICE, self.breadth(self.font, self.caption)) if self.caption else (self.base, 0)
        self.widths["recording"] = max(self.narrow, wanted)
        self.fit()

    def enter(self, phase):
        if (self.caption or self.reading) and phase != "recording":
            self.caption, self.reading, self.tall = "", False, self.base
        if phase == "leaving":
            self.drawn = self.phase  # What is on the tab rides out with it.
        else:
            self.drawn, self.before = phase, self.phase
            if phase != "done" or self.before != "processing":  # The capsule is there already, and becomes the tick.
                self.mark = Spring(0, .24)
        if phase == "processing" or phase == "done" and self.phase != "processing":
            self.slide = Spring(0, .3)
        self.melt = self.melt if phase == "leaving" and self.drawn == "done" else Spring(0, .4, .82)
        self.phase, self.since = phase, time.monotonic()

    def process(self):
        if self.visible:
            self.enter("processing")

    def finish(self, sent=True, message=""):
        """Show the outcome briefly, then leave."""
        if self.visible:
            self.message = message
            if sent:
                self.widths["done"] = self.breadth(self.font, message) + 26 if message else 64
                self.fit()
            self.enter("done" if sent else "error")

    def hide(self):
        if self.visible and self.phase != "leaving":
            self.enter("leaving")

    def tick(self, capture=None):
        """Advance and paint one frame. The app's Tk timer drives this; it never waits or takes focus."""
        if not self.visible and self.notices:
            self.open_notice()
        if not self.visible or not self.handle:
            return
        now = time.monotonic()
        step, self.last = min(now - self.last, .05), now
        if self.phase in self.HOLD and now - self.since > self.HOLD[self.phase]:
            self.enter("leaving")
        leaving = self.phase == "leaving"
        if theme.motion_enabled():
            self.present.update(0 if leaving else 1, step)
            self.wide.update(self.widths.get(self.phase, self.wide.value), step)
            self.high.update(self.tall, step)
            self.mark.update(1, step)
            self.roll.update(0, step)
            if self.phase == "processing":
                place = (27 * self.mark.value - 8) * math.sin((now - self.since) * 4.4)
                self.slide.speed, self.slide.value = (place - self.slide.value) / max(step, .001), place
            elif self.drawn == "done":
                self.slide.update(0, step)
                self.melt.update(1, step)
        else:
            self.present.value, self.mark.value, self.roll.value = 0 if leaving else 1, 1, 0
            if self.drawn == "done":
                self.slide.value, self.melt.value = 0, 1
            self.wide.value, self.high.value = self.widths.get(self.phase, self.wide.value), self.tall
        if leaving and self.present.value < .02:
            self.remove()
            return
        level = capture.level if capture else 0
        if capture:
            self.elapsed = int(now - capture.started)
        for index, bar in enumerate(self.bars):
            goal = bar_amplitude(level, self.WEIGHTS[index] * 2.4, index, now) if self.phase == "recording" else 0
            bar.update(goal, step)
        self.paint(self.render(now), 1.0 if self.notch else min(1.0, max(0.0, self.present.value)))

    def render(self, now):
        zoom = scale() * self.sampling
        size = (round(self.width * self.sampling), round(self.height * self.sampling))
        present, middle = self.present.value, size[0] / 2
        half = self.wide.value * zoom / 2
        tall = self.high.value * zoom
        if self.notch:
            # Drop from the screen edge; overshoot stretches the tab instead of detaching it.
            bottom, top, radius = tall * present, -tall, 12 * zoom
        else:
            bottom = size[1] - (self.MARGIN - (1 - present) * 12) * zoom
            top, radius = bottom - tall, min(tall / 2, 22 * zoom)
        face = "#000000" if self.notch else "#1f1e1b"
        shape = size, zoom, face, *map(round, (half, top, bottom, radius))
        if self.ground[0] != shape:  # It stands still most of the time, and its shadow is the slowest part.
            self.ground = shape, self.draw_ground(*shape)
        image = self.ground[1].copy()
        draw = ImageDraw.Draw(image)
        center = bottom - tall / 2
        appear = min(1.0, max(0.0, self.mark.value))
        fading = max(0.0, 1 - appear * 1.6)
        if self.drawn == "recording":
            if self.reading:
                self.draw_words(image, middle - half, bottom - tall, half * 2, bottom, zoom, now, face)
                center = bottom - tall + 20 * zoom
            elif self.caption:
                write(image, middle, center + 14 * zoom, self.caption, self.font, mix(face, self.caption_color, appear))
                center -= 10 * zoom
            self.draw_wave(draw, middle, center, zoom)
            if self.timer:
                self.draw_timer(image, draw, middle, half, center, zoom, now, appear, face)
        elif self.drawn in ("processing", "done"):
            if self.before == "recording" and fading:  # The voice settles into the rail.
                self.draw_wave(draw, middle, center, zoom, mix(face, self.CREAM, fading))
                if self.timer:
                    self.draw_timer(image, draw, middle, half, center, zoom, now, fading, face)
            words = self.message if self.drawn == "done" else ""
            solid = min(1.0, max(0.0, self.melt.value))
            left = (half - 22 * zoom) * solid if words else 0
            if self.drawn == "done" and .14 < now - self.since < .6 and self.phase == "done" and theme.motion_enabled():
                self.draw_spark(draw, middle - left, center, zoom, (now - self.since - .14) / .46, face)
            self.draw_carriage(draw, middle - left, center, zoom, appear, face)
            if words and solid > .9:  # The tick has left the place where they appear.
                write(image, middle + 11 * zoom, center, words, self.font, mix(face, "#d8efe0", (solid - .9) / .1))
        elif self.drawn == "error":
            write(image, middle, center, self.message, self.font, mix(face, "#f0b8ae", appear))
        elif self.drawn == "notice":
            write(image, middle, center - 11 * zoom, self.title, self.font, mix(face, "#6fc6a9", appear))
            write(image, middle, center + 10 * zoom, self.text, self.large, mix(face, self.CREAM, appear))
        return image.convert("RGBa").reduce(self.sampling)  # Layered windows need premultiplied color.

    @staticmethod
    def draw_ground(size, zoom, face, half, top, bottom, radius):
        """The black shape and its shadow."""
        image, middle = Image.new("RGBA", size), size[0] / 2
        draw = ImageDraw.Draw(image)
        for spread in range(6, 0, -1):
            grow = spread * 1.6 * zoom
            draw.rounded_rectangle((middle - half - grow, top - grow + 2 * zoom, middle + half + grow, bottom + grow + 2 * zoom),
                                   radius + grow, fill=(20, 18, 14, 9 * (7 - spread)))
        draw.rounded_rectangle((middle - half, top, middle + half, bottom), radius, fill=face)
        return image

    def draw_words(self, image, left, top, wide, bottom, zoom, now, face):
        """Each new word lights up in mint and settles. A word waits until the growing tab has room for it."""
        for row, line in enumerate(self.words):
            y = top + (44 + self.LINE * (row + self.roll.value)) * zoom
            room = min(1.0, max(0.0, (bottom - y - 7 * zoom) / (6 * zoom)))
            older = row < len(self.words) - 1
            for word, start, width, born in line:
                if start + width + 22 * zoom <= wide and room:
                    fresh = max(0.0, 1 - (now - born) / .45) if theme.motion_enabled() else 0
                    color = mix("#a9c9bd" if older else self.CREAM, "#6fe0b8", fresh)
                    write(image, left + 14 * zoom + start, y, word, self.medium, mix(face, color, round(room, 1)), "lm")

    def draw_timer(self, image, draw, middle, half, center, zoom, now, appear, face):
        # The Mac power light, breathing while Notype listens.
        breath = .72 + .28 * math.sin(now * 3.4) if theme.motion_enabled() else 1
        x, dot = middle - half + 17 * zoom, 3.4 * zoom
        draw.ellipse((x - dot, center - dot, x + dot, center + dot), fill=mix(face, "#4fc79e", breath * appear))
        write(image, middle + half - 14 * zoom, center, f"{self.elapsed // 60}:{self.elapsed % 60:02d}", self.font, mix(face, self.CREAM, appear), "rm")

    def draw_wave(self, draw, middle, center, zoom, color=CREAM):
        low, high = 3.5, self.base * .56
        for index, bar in enumerate(self.bars):
            x = middle + (index - 4) * 6 * zoom
            half = (low + (high - low) * min(1.0, max(0.0, bar.value))) / 2 * zoom
            draw.rounded_rectangle((x - 1.6 * zoom, center - half, x + 1.6 * zoom, center + half), 1.6 * zoom, fill=color)

    def draw_spark(self, draw, middle, center, zoom, progress, face):
        """Short strokes that fly from the tick the moment the words land."""
        out, color = 1 - (1 - progress) ** 3, mix("#6fc6a9", face, progress)
        for index in range(8):
            turn = math.pi / 4 * index + .39
            near, far = (8 + 4 * out) * zoom, (9 + 6 * min(1, out * 1.25)) * zoom
            draw.line((middle + near * 1.25 * math.cos(turn), center + near * .72 * math.sin(turn),
                       middle + far * 1.25 * math.cos(turn), center + far * .72 * math.sin(turn)), fill=color, width=max(1, round(1.5 * zoom * (1 - progress * .6))))

    def draw_carriage(self, draw, middle, center, zoom, appear, face):
        """The Mac processing indicator, a walnut capsule travelling along the typewriter rail. Once done, it bends into a tick."""
        melt = self.melt.value
        solid = min(1.0, max(0.0, melt))
        rail = 27 * zoom * appear * (1 - solid)
        if rail > zoom:
            draw.rounded_rectangle((middle - rail, center - .9 * zoom, middle + rail, center + .9 * zoom), .9 * zoom,
                                   fill=mix(face, "#a5a8a7", appear * (1 - solid)))
        # The same three points are the capsule's two ends and middle, then the tick's.
        points = [(middle + (self.slide.value + between(x, tick_x, melt) * appear) * zoom, center + tick_y * melt * appear * zoom)
                  for x, (tick_x, tick_y) in zip((-3.8, 0, 3.8), ((-6, 0), (-1.5, 4.5), (6.5, -4.5)))]
        thick = max(1, round(between(8.4, 2.4, solid) * zoom * appear))
        color, reach = mix("#9e6b42", "#6fc6a9", solid), (thick - 1) / 2
        draw.line(points, fill=color, width=thick)
        for x, y in points:  # Round ends and a round bend
            draw.ellipse((x - reach, y - reach, x + reach, y + reach), fill=color)
        if solid < .4 and appear > .8:
            (left, y), _, (right, _) = points
            draw.rounded_rectangle((left - 1.2 * zoom, y - 2.8 * zoom, right + 1.2 * zoom, y - 1.6 * zoom), .6 * zoom,
                                   fill=mix(color, "#c79a72", 1 - solid / .4))

    def paint(self, image, opacity=1.0):
        screen = user32.GetDC(None)
        memory = gdi32.CreateCompatibleDC(screen)
        bits = ct.c_void_p()
        info = BitmapInfo(header=BitmapHeader(size=ct.sizeof(BitmapHeader), width=self.width,
                                              height=-self.height, planes=1, bits=32))
        bitmap = gdi32.CreateDIBSection(screen, ct.byref(info), 0, ct.byref(bits), None, 0)
        if not bitmap or not memory or not bits:
            if bitmap:
                gdi32.DeleteObject(bitmap)
            if memory:
                gdi32.DeleteDC(memory)
            user32.ReleaseDC(None, screen)
            return
        previous = gdi32.SelectObject(memory, bitmap)
        try:
            data = image.tobytes("raw", "BGRa")
            ct.memmove(bits, data, len(data))
            destination = wt.POINT(self.x, self.y)
            source = wt.POINT(0, 0)
            size = wt.SIZE(self.width, self.height)
            blend = Blend(0, 0, round(255 * opacity), 1)
            if user32.UpdateLayeredWindow(self.handle, screen, ct.byref(destination), ct.byref(size), memory,
                                          ct.byref(source), 0, ct.byref(blend), 2) and not self.shown:
                self.shown = True
                user32.SetWindowPos(self.handle, wt.HWND(-1), self.x, self.y, self.width, self.height,
                                    0x0010 | 0x0040)  # SWP_NOACTIVATE | SWP_SHOWWINDOW
        finally:
            gdi32.SelectObject(memory, previous)
            gdi32.DeleteObject(bitmap)
            gdi32.DeleteDC(memory)
            user32.ReleaseDC(None, screen)

    def remove(self):
        if self.handle:
            user32.ShowWindow(self.handle, 0)
        self.visible = self.shown = False

    def close(self):
        self.remove()
        if self.handle:
            user32.DestroyWindow(self.handle)
            self.handle = None
        if self.registered:
            user32.UnregisterClassW(self.name, self.instance)


class LiveOverlay:
    """The overlay on a thread of its own, so it keeps moving while the app checks a field, pastes or redraws its window."""

    FRAME = 1 / 60

    def __init__(self):
        self.requests = queue.SimpleQueue()
        self.capture = None  # The recording whose level is shown.
        self.overlay = None
        ready = threading.Event()
        self.thread = threading.Thread(target=self.run, args=(ready,), name="Overlay", daemon=True)
        self.thread.start()
        ready.wait(5)

    def run(self, ready):
        overlay = self.overlay = RecordingOverlay(None)  # Windows ties a window to the thread that made it.
        ready.set()
        message, due = wt.MSG(), 0.0
        while True:
            moving = overlay.visible or overlay.notices and overlay.handle
            try:
                request = self.requests.get(timeout=max(.001, due - time.monotonic()) if moving else .05)
            except queue.Empty:
                request = ()
            if request is None:
                overlay.close()
                return
            try:
                if request:
                    name, arguments = request
                    getattr(overlay, name)(*arguments)
                now = time.monotonic()
                if now >= due or request and request[0] == "show":
                    due = now + self.FRAME
                    overlay.tick(self.capture)
            except Exception:  # A picture that cannot be drawn must never stop later ones.
                overlay.remove()
            while user32.PeekMessageW(ct.byref(message), None, 0, 0, 1):
                user32.DispatchMessageW(ct.byref(message))

    def __getattr__(self, name):
        if name in ("show", "say", "live", "process", "finish", "hide", "notice"):
            return lambda *arguments: self.requests.put((name, arguments))
        return getattr(self.overlay, name)

    def close(self):
        self.requests.put(None)
        self.thread.join(2)

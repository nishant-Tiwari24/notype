"""Notype's look for Tk: beige paper, black slabs, big Garamond and big keys. See DESIGN.md."""

import bisect
import ctypes as ct
from ctypes import wintypes as wt
import math
import time
import tkinter as tk
from tkinter import ttk
from tkinter.font import Font

from PIL import Image, ImageDraw, ImageFont, ImageTk

from letters import resource_path

PAGE = "#efeadf"
FIELD = "#ffffff"  # Anything you can type in or pick from.
TINT = "#dfd7c5"  # Buttons and chips.
LINE = "#d3cab7"
EDGE = "#a0957f"  # The outline of a field.
INK = "#1c1b19"
SOFT = "#5b554a"
GREEN = "#034f46"
NIGHT, NIGHT_TEXT, NIGHT_SOFT, NIGHT_LINE = INK, PAGE, "#b3ab9b", "#3d3a35"  # The black slabs, and what is written on them.
MINT = "#d8efe0"
RED = "#c8453b"
AMBER = "#c08a1e"

SURFACES = {"": PAGE, "Night.": NIGHT}
SANS, STRONG, SERIF, TYPE, ICONS = "Figtree", "Figtree SemiBold", "EB Garamond Medium", "Special Elite", "Segoe MDL2 Assets"
scale = 1.0
user32 = ct.WinDLL("user32")
user32.GetAncestor.argtypes = [wt.HWND, wt.UINT]
user32.GetAncestor.restype = wt.HWND


def enable_dpi():
    """Draw at native resolution instead of letting Windows stretch the window. Call before Tk starts."""
    try:
        ct.WinDLL("shcore").SetProcessDpiAwareness(1)
    except (OSError, AttributeError):
        pass


def motion_enabled():
    """Follow Windows' "Animation effects" accessibility setting."""
    enabled = ct.c_int(1)
    user32.SystemParametersInfoW(0x1042, 0, ct.byref(enabled), 0)  # SPI_GETCLIENTAREAANIMATION
    return bool(enabled.value)


def dress(window):
    """Continue the page's beige across the title bar (Windows 11; ignored elsewhere)."""
    frame = user32.GetAncestor(window.winfo_id(), 2)
    for attribute, color in ((35, PAGE), (36, INK)):  # Caption and text
        value = ct.c_int(int.from_bytes(bytes.fromhex(color[1:]), "little"))
        ct.WinDLL("dwmapi").DwmSetWindowAttribute(wt.HWND(frame), attribute, ct.byref(value), 4)


def px(*values):
    scaled = tuple(round(value * scale) for value in values)
    return scaled[0] if len(scaled) == 1 else scaled


def size_window(window, size, minimum):
    """Apply a scaled size that still fits the screen at high display scaling, in a place where all of it can be seen."""
    screen = window.winfo_screenwidth(), window.winfo_screenheight()
    room = screen[0] - px(20), screen[1] - px(80)
    width, height = map(min, px(*size), room)
    # Windows' own choice may hang over the bottom. The rest leaves space for the title bar and the taskbar.
    window.geometry(f"{width}x{height}+{(screen[0] - width) // 2}+{(room[1] - height) // 2}")
    window.minsize(*map(min, px(*minimum), room))


def ease(progress):
    return 1 - (1 - progress) ** 3


def mix(first, second, amount):
    pairs = zip(bytes.fromhex(first[1:]), bytes.fromhex(second[1:]))
    return "#" + "".join(f"{round(a + (b - a) * amount):02x}" for a, b in pairs)


def animate(widget, milliseconds, step, done=None):
    """Run step(0..1) on Tk's timer. Never touches focus. Returns a function that cancels it."""
    root, start, alive = widget._root(), time.perf_counter(), [True]

    def tick():
        if not alive[0] or not widget.winfo_exists():
            return
        progress = min(1.0, (time.perf_counter() - start) * 1000 / milliseconds) if motion_enabled() else 1.0
        step(ease(progress))
        if progress < 1:
            root.after(12, tick)
        elif done:
            done()

    tick()
    return lambda: alive.__setitem__(0, False)


def rounded(width, height, radius, fill, outline=None, line=1):
    """An antialiased rounded rectangle, sized in physical pixels."""
    image = Image.new("RGBA", (width * 4, height * 4))
    ImageDraw.Draw(image).rounded_rectangle((0, 0, width * 4 - 1, height * 4 - 1), radius * 4, fill, outline,
                                            line * 4 if outline else 0)
    return image.resize((width, height), Image.Resampling.LANCZOS)


def flatten(image, ground):
    """Tk redraws opaque images many times faster than translucent ones, so bake in the surface behind them."""
    flat = Image.new("RGB", image.size, ground)
    flat.paste(image, mask=image.getchannel("A"))
    return flat


def lettering(text, size, color=INK, ground=PAGE, accent=None):
    """Set display type at any size: EB Garamond, drawn close together, with *starred* words in italic, which may have its own color."""
    fonts = []
    for name in ("EBGaramond.ttf", "EBGaramond-Italic.ttf"):
        fonts.append(ImageFont.truetype(str(resource_path("Fonts") / name), size))
        fonts[-1].set_variation_by_axes([500])
    lines, slanted = [], False
    for line in text.split("\n"):
        x, glyphs = 0.0, []
        for part, run in enumerate(line.split("*")):
            slanted = slanted != bool(part)
            font = fonts[slanted]
            for index, letter in enumerate(run):
                glyphs.append((x, letter, font))
                x += font.getlength(run[index:index + 2]) - font.getlength(run[index + 1:index + 2]) - size * .025
        lines.append((x, glyphs))
    side, leading = round(size * .08), round(size * .88)
    image = Image.new("RGB", (round(max(width for width, _ in lines)) + 2 * side, leading * len(lines) + round(size * .3)), ground)
    draw = ImageDraw.Draw(image)
    for row, (_width, glyphs) in enumerate(lines):
        for x, letter, font in glyphs:
            draw.text((side + x, row * leading + round(size * .84)), letter, accent if accent and font is fonts[1] else color, font, anchor="ls")
    return image


def headline(parent, text, size):
    """A label showing lettering. The plain words stay its text."""
    ground = SURFACES[surface(parent)]
    photo = ImageTk.PhotoImage(lettering(text, px(size), INK if ground == PAGE else NIGHT_TEXT, ground), master=parent)
    widget = tk.Label(parent, image=photo, text=text.replace("*", ""), background=ground, borderwidth=0, padx=0, pady=0)
    widget.photo = photo
    return widget


def surface(parent):
    """The style prefix that matches the surface a widget sits on."""
    try:
        return "Night." if "Night" in str(parent.cget("style")) else ""
    except tk.TclError:
        return ""


def apply(root):
    global scale
    scale = root.winfo_fpixels("1i") / 96
    root.theme = {}
    root.configure(background=PAGE)
    root.update_idletasks()
    dress(root)
    root.bind_class("Toplevel", "<Map>", lambda event: dress(event.widget), add="+")
    style = ttk.Style(root)
    style.theme_use("clam")
    photos = root.theme.setdefault("photos", [])

    def photo(image, ground):
        photos.append(ImageTk.PhotoImage(flatten(image, ground), master=root))
        return photos[-1]

    def box(name, ground, radius, fill, outline=None, states=(), line=None):
        """A stretchable rounded surface. Fewer image tiles draw faster: a fixed line height needs only three."""
        width, height = px(radius) * 2 + px(280), px(line) if line else px(radius) * 2 + px(200)

        def draw(face, edge, thickness=1):
            return photo(rounded(width, height, px(radius), face, edge, px(thickness)), ground)
        style.element_create(name, "image", draw(fill, outline), *((*state, draw(*colors)) for state, colors in states),
                             border=(px(radius), 0) if line else px(radius), padding=px(2), sticky="ew" if line else "nsew",
                             width=px(radius) * 2, height=height if line else px(radius) * 2)

    style.configure(".", background=PAGE, foreground=INK, font=(SANS, 10), borderwidth=0, focuscolor=GREEN,
                    troughcolor=TINT, fieldbackground=FIELD, insertcolor=GREEN, selectbackground=GREEN,
                    selectforeground=PAGE)

    # Surfaces
    box("Field.line", PAGE, 8, FIELD, EDGE, [(("focus",), (FIELD, GREEN, 2))], 30)
    box("Field.surface", PAGE, 10, FIELD, EDGE, [(("focus",), (FIELD, GREEN, 2))])
    style.layout("Field.TFrame", [("Field.surface", {"sticky": "nsew"})])
    style.configure("Night.TFrame", background=NIGHT)
    style.configure("Line.TFrame", background=LINE)
    root.theme["key"] = {}

    # Text
    for name, font, color in (("TLabel", (SANS, 10), INK), ("Hint.TLabel", (SANS, 9), SOFT),
                              ("Title.TLabel", (SERIF, 28), INK), ("Heading.TLabel", (SERIF, 19), INK)):
        style.configure(name, font=font, foreground=color, background=PAGE)
        style.configure("Night." + name, font=font, foreground=NIGHT_SOFT if color == SOFT else NIGHT_TEXT, background=NIGHT)

    # Buttons
    for name, background, fill, hover, pressed, color in (
            ("", PAGE, TINT, mix(TINT, INK, .08), mix(TINT, INK, .16), INK),
            ("Primary.", PAGE, INK, "#3b3833", "#000000", PAGE),
            ("Danger.", PAGE, TINT, "#f3cfc8", "#eab8af", "#96281f"),
            ("Night.", NIGHT, NIGHT_LINE, "#4f4b44", "#2c2a26", NIGHT_TEXT),
            ("Night.Primary.", NIGHT, PAGE, FIELD, TINT, INK),
            ("Night.Mint.", NIGHT, MINT, "#ecf8f0", "#b9dcc6", "#02342e")):
        ring = AMBER if background == NIGHT or name == "Primary." else GREEN
        box(name + "Key", background, 15, fill, None, [
            (("disabled",), (mix(background, TINT, .5), None)), (("pressed",), (pressed, None)), (("focus",), (hover, ring, 2)),
            (("active",), (hover, None))], 30)
        style.layout(name + "TButton", [(name + "Key", {"sticky": "nsew", "children": [
            ("Button.padding", {"sticky": "nsew", "children": [("Button.label", {"sticky": "nsew"})]})]})])
        style.configure(name + "TButton", background=background, foreground=color, width=0, anchor="center",
                        padding=px(14, 4), font=(STRONG, 10))
        style.map(name + "TButton", foreground=[("disabled", "#857c6b")], background=[])

    # Fields
    chevron = Image.new("RGBA", (88, 64))  # The spare width is the right margin; Tk would tile a narrower image.
    ImageDraw.Draw(chevron).line((16, 25, 32, 41, 48, 25), fill=SOFT, width=6, joint="curve")
    style.element_create("Chevron.downarrow", "image", photo(chevron.resize(px(22, 16), Image.Resampling.LANCZOS), FIELD))
    for widget, prefix, extra in (
            ("TEntry", "Entry", []),
            ("TCombobox", "Combobox", [("Chevron.downarrow", {"side": "right", "sticky": ""})]),
            ("TSpinbox", "Spinbox", [("null", {"side": "right", "sticky": "", "children": [
                ("Spinbox.uparrow", {"side": "top", "sticky": "e"}),
                ("Spinbox.downarrow", {"side": "bottom", "sticky": "e"})]})])):
        inner = (f"{prefix}.padding", {"sticky": "nsew", "children": [(f"{prefix}.textarea", {"sticky": "nsew"})]})
        style.layout(widget, [("Field.line", {"sticky": "nsew", "children": [*extra, inner]})])
        style.configure(widget, background=PAGE, foreground=INK, padding=px(7, 4))
        style.map(widget, background=[], fieldbackground=[], foreground=[("disabled", SOFT)],
                  selectbackground=[("readonly", FIELD)], selectforeground=[("readonly", INK)])
    style.configure("TSpinbox", arrowsize=px(9), arrowcolor=SOFT, bordercolor=FIELD, lightcolor=FIELD, darkcolor=FIELD)
    style.map("TSpinbox", arrowcolor=[])
    style.layout("Bare.TEntry", [("Entry.padding", {"sticky": "nsew", "children": [("Entry.textarea", {"sticky": "nsew"})]})])
    style.configure("Bare.TEntry", background=FIELD, padding=0)
    style.layout("Title.TEntry", [("Entry.padding", {"sticky": "nsew", "children": [("Entry.textarea", {"sticky": "nsew"})]})])
    style.configure("Title.TEntry", background=PAGE, fieldbackground=PAGE, foreground=INK, padding=0)
    style.map("Title.TEntry", foreground=[("disabled", INK)])
    for option, value in (("background", FIELD), ("foreground", INK), ("selectBackground", INK),
                          ("selectForeground", PAGE), ("borderWidth", px(5)), ("relief", "flat"), ("font", (SANS, 10))):
        root.option_add(f"*TCombobox*Listbox.{option}", value)
    for option, value in (("background", FIELD), ("foreground", INK), ("activeBackground", INK),
                          ("activeForeground", PAGE), ("font", (SANS, 10))):
        root.option_add(f"*Menu.{option}", value)
    for name in ("TCombobox", "TSpinbox"):
        root.unbind_class(name, "<MouseWheel>")  # Scrolling a page must not change the setting under the pointer.

    # Switches: one image per animation step, with and without the keyboard focus ring.
    width, height = px(38, 22)
    root.theme["switch"] = {}
    for prefix, ring in ((prefix, ring) for prefix in SURFACES for ring in (False, True)):
        ground, lit, knob = (NIGHT, MINT, "#02342e") if prefix else (PAGE, GREEN, "#ffffff")
        frames = root.theme["switch"][prefix, ring] = []
        for step in range(9):
            image = rounded(width + px(6), height + px(6), height // 2 + px(3), ground, lit if ring else None, px(1.5))
            image.alpha_composite(rounded(width, height, height // 2, mix("#8d8371", lit, step / 8)), px(3, 3))
            size = height - px(6)
            image.alpha_composite(rounded(size, size, size // 2, mix("#ffffff", knob, step / 8)),
                                  (px(6) + round((width - height) * step / 8), px(6)))
            frames.append(photo(image, ground))
    for prefix, ground in SURFACES.items():
        name = prefix + "Switch.TCheckbutton"
        style.layout(name, [("Checkbutton.label", {"sticky": "nsew"})])
        style.configure(name, background=ground)
        style.map(name, background=[])

    # Scrollbars and sliders
    thumb = px(6)
    for prefix, ground in ((*SURFACES.items(), ("Field.", FIELD))):
        def bar(color):
            image = Image.new("RGBA", (thumb + px(6), px(96)))
            image.alpha_composite(rounded(thumb, px(96), thumb // 2, color), (px(3), 0))
            return photo(image, ground)
        style.element_create(prefix + "Slim.thumb", "image", bar(mix(ground, "#8d8371", .5)), ("pressed", bar("#8d8371")),
                             ("active", bar("#8d8371")), border=(0, px(4)), sticky="ns", height=px(24))
        name = prefix + "Vertical.TScrollbar"
        style.layout(name, [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
            (prefix + "Slim.thumb", {"sticky": "nsew"})]})])
        style.configure(name, background=ground, troughcolor=ground, bordercolor=ground, lightcolor=ground, darkcolor=ground)
        style.map(name, background=[])
    trough = Image.new("RGBA", px(96, 18))
    trough.alpha_composite(rounded(px(96), px(4), px(2), "#c4baa5"), (0, px(7)))
    style.element_create("Slim.trough", "image", photo(trough, PAGE), border=(px(3), 0), sticky="ew", width=px(8))
    knobs = [photo(rounded(px(16), px(16), px(8), color), PAGE) for color in (INK, GREEN)]
    style.element_create("Slim.slider", "image", knobs[0], ("active", knobs[1]), sticky="")
    style.layout("Horizontal.TScale", [("Slim.trough", {"sticky": "ew", "children": [
        ("Slim.slider", {"side": "left", "sticky": ""})]})])
    style.configure("Horizontal.TScale", background=PAGE)
    style.map("Horizontal.TScale", background=[])
    return style


def label(parent, text="", kind="", **options):
    return ttk.Label(parent, text=text, style=surface(parent) + kind + "TLabel", **options)


def wrapped(parent, text="", kind="", **options):
    """A label that rewraps to whatever width it is given; pack it with fill="x"."""
    widget = label(parent, text, kind, justify="left", **options)
    width = [0]

    def rewrap(event):
        if event.width != width[0] and event.width > px(80):
            width[0] = event.width
            widget.configure(wraplength=event.width)
    widget.bind("<Configure>", rewrap)
    return widget


def button(parent, text, command, kind="", **options):
    return ttk.Button(parent, text=text, command=command, style=surface(parent) + kind + "TButton", **options)


def combobox(parent, variable, values, **options):
    return ttk.Combobox(parent, textvariable=variable, values=values, font=(SANS, 10), **options)


def entry(parent, variable, **options):
    return ttk.Entry(parent, textvariable=variable, font=(SANS, 10), **options)


def field(parent, padding=(10, 8)):
    """A field that shows a focus ring for the Text, Listbox or Entry inside it."""
    frame = ttk.Frame(parent, style="Field.TFrame", padding=px(*padding))
    frame.bind_class(str(frame), "<FocusIn>", lambda _event: frame.state(["focus"]))
    frame.bind_class(str(frame), "<FocusOut>", lambda _event: frame.state(["!focus"]))
    return frame


def inside(frame, widget):
    widget.bindtags((*widget.bindtags(), str(frame)))
    widget.pack(side="left", fill="both", expand=True)
    return widget


def scrolled(frame, widget, empty="", style="Field."):
    """Add a scrollbar that appears when needed, and a line that explains the widget while it is empty."""
    note = tk.Label(frame, text=empty, font=(SANS, 10), foreground=NIGHT_SOFT if style == "Night." else SOFT,
                    background=widget.cget("background"), justify="left", anchor="nw", padx=0, pady=0, borderwidth=0)
    note.bind("<Button-1>", lambda _event: widget.focus_set())
    note.bind("<Configure>", lambda event: note.configure(wraplength=event.width))

    bar = ttk.Scrollbar(frame, command=widget.yview, style=style + "Vertical.TScrollbar")

    def update(first, last):
        # Placed over the edge, so appearing never changes the layout.
        if float(first) > 0 or float(last) < 1:
            bar.place(relx=1, rely=0, relheight=1, anchor="ne")
        else:
            bar.place_forget()
        bar.set(first, last)
        explain()

    def explain(_event=None):
        filled = widget.size() if isinstance(widget, tk.Listbox) else widget.compare("end-1c", ">", "1.0")
        if empty and not filled:
            note.place(x=0, y=0, relwidth=1)
        else:
            note.place_forget()
        if isinstance(widget, tk.Text) and widget.edit_modified():
            widget.edit_modified(False)  # Ask to be told about the next change too.
    if empty and isinstance(widget, tk.Text):
        widget.bind("<<Modified>>", explain)
    widget.configure(yscrollcommand=update)
    return inside(frame, widget)


def text(parent, height, font=(SANS, 11), empty="", **options):
    """Return a Text whose frame is widget.master; pack the frame. On a black slab it has no outline."""
    night = surface(parent) == "Night."
    frame = ttk.Frame(parent, style="Night.TFrame") if night else field(parent)
    ground, ink = (NIGHT, NIGHT_TEXT) if night else (FIELD, INK)
    return scrolled(frame, tk.Text(frame, height=height, wrap="word", font=font, background=ground, foreground=ink,
                                   insertbackground=MINT if night else GREEN, selectbackground=MINT if night else GREEN,
                                   selectforeground=INK if night else FIELD, relief="flat", borderwidth=0,
                                   highlightthickness=0, spacing3=px(2), **options), empty, "Night." if night else "Field.")


def listbox(parent, height, empty="", **options):
    frame = field(parent)
    settings = dict(background=FIELD, foreground=INK, selectbackground=INK, selectforeground=PAGE, font=(SANS, 10),
                    relief="flat", borderwidth=0, highlightthickness=0, activestyle="none", exportselection=False)
    return scrolled(frame, tk.Listbox(frame, height=height, **{**settings, **options}), empty)


def search(parent, variable, **options):
    frame = field(parent, (10, 6))
    ttk.Label(frame, text="\ue721", font=(ICONS, 9), foreground=SOFT, background=FIELD).pack(side="left", padx=(0, px(8)))
    inside(frame, ttk.Entry(frame, textvariable=variable, style="Bare.TEntry", font=(SANS, 10), **options))
    return frame


class Slab(ttk.Frame):
    """A black panel that rises from the bottom of the page with round shoulders. Put widgets in its body."""

    def __init__(self, parent, radius, padding):
        super().__init__(parent, style="Night.TFrame")
        radius = px(radius)
        curve = flatten(rounded(radius * 2, radius * 2, radius, NIGHT), PAGE)
        self.photos = [ImageTk.PhotoImage(curve.crop((x, 0, x + radius, radius)), master=parent) for x in (0, radius)]
        top = tk.Canvas(self, height=radius, width=1, background=NIGHT, highlightthickness=0, borderwidth=0)
        top.pack(fill="x")
        top.create_image(0, 0, image=self.photos[0], anchor="nw")
        right = top.create_image(0, 0, image=self.photos[1], anchor="ne")
        top.bind("<Configure>", lambda event: top.coords(right, event.width, 0))
        self.body = ttk.Frame(self, style="Night.TFrame", padding=px(*padding))
        self.body.pack(fill="both", expand=True)


def section(parent, title, hint=None):
    """A heading followed by its rows."""
    label(parent, title, "Heading.").pack(anchor="w", pady=px(8, 0 if hint else 6))
    if hint:
        wrapped(parent, hint, "Hint.").pack(fill="x", pady=px(0, 8))
    return Card(parent)


class Card(tk.Canvas):
    """Labelled rows between hairlines, drawn on one canvas.

    Windows charges for every child window when a page is shown or scrolled, so only the controls are widgets.
    """

    def __init__(self, parent):
        super().__init__(parent, background=PAGE, highlightthickness=0, borderwidth=0, height=1, width=1)
        self.rows, self.pending = [], None
        self.pack(fill="x", pady=px(0, 26))
        self.bind("<Configure>", lambda _event: self.arrange())
        self.bind("<Button-1>", self.click)

    def row(self, title, hint=None):
        row = Row(self, title, hint)
        self.rows.append(row)
        return row

    def switch(self, title, variable, hint=None):
        row = self.row(title, hint)
        row.control = row.add(Switch(self, variable))

    def click(self, event):
        for row in self.rows:
            if row.top <= event.y < row.bottom and row.control:
                row.control.invoke()

    def arrange(self):
        width = self.winfo_width()
        if width < px(60):
            return
        self.delete("surface")
        y = 0
        for row in self.rows:
            self.create_line(0, y, width, y, fill=LINE, tags="surface")
            y = row.arrange(y, width)
        self.fit(y)

    def fit(self, height):
        if int(self.cget("height")) != height:
            self.configure(height=height)


class Row:
    def __init__(self, card, title, hint):
        self.card, self.controls, self.control = card, [], None
        self.top = self.bottom = 0
        self.title = card.create_text(0, 0, text=title, font=(SANS, 10), fill=INK, anchor="nw")
        self.hint = card.create_text(0, 0, text=hint, font=(SANS, 9), fill=SOFT, anchor="nw") if hint else None

    def add(self, widget):
        """Place a control at the right edge; later ones go to its left."""
        self.controls.append((widget, self.card.create_window(0, 0, window=widget, anchor="e")))
        return widget

    def arrange(self, y, width):
        card, right, tall = self.card, width, 0
        for widget, _item in self.controls:
            right -= widget.winfo_reqwidth() + px(8)
            tall = max(tall, widget.winfo_reqheight())
        words = 0
        for item in filter(None, (self.title, self.hint)):
            card.itemconfigure(item, width=max(px(90), right - px(12)))
            box = card.bbox(item)
            words += box[3] - box[1] + (px(1) if words else 0)
        self.top, self.bottom = y, y + max(words + px(20), tall + px(14), px(46))
        middle, place = (self.top + self.bottom) // 2, y + (self.bottom - y - words) // 2
        for item in filter(None, (self.title, self.hint)):
            card.coords(item, 0, place)
            box = card.bbox(item)
            place += box[3] - box[1] + px(1)
        x = width
        for widget, item in self.controls:
            card.coords(item, x, middle)
            x -= widget.winfo_reqwidth() + px(8)
        return self.bottom


class Switch(ttk.Checkbutton):
    """A keyboard-accessible checkbutton drawn as a sliding switch."""

    def __init__(self, parent, variable):
        self.frames, self.ring, self.ground = parent._root().theme["switch"], False, surface(parent)
        self.position = 8 if variable.get() else 0
        super().__init__(parent, variable=variable, style=self.ground + "Switch.TCheckbutton")
        self.paint()
        self.variable, self.cancel = variable, None
        self.trace = variable.trace_add("write", self.slide)
        self.bind("<FocusIn>", lambda _event: self.paint(True))
        self.bind("<FocusOut>", lambda _event: self.paint(False))

    def paint(self, ring=None):
        self.ring = self.ring if ring is None else ring
        self.configure(image=self.frames[self.ground, self.ring][self.position])

    def slide(self, *_):
        if self.cancel:
            self.cancel()
        start, end = self.position, 8 if self.variable.get() else 0

        def step(progress):
            self.position = round(start + (end - start) * progress)
            self.paint()
        self.cancel = animate(self, 150, step)

    def destroy(self):
        self.variable.trace_remove("write", self.trace)
        super().destroy()


class Keycaps(tk.Canvas):
    def __init__(self, parent, shortcut):
        super().__init__(parent, background=PAGE, highlightthickness=0, borderwidth=0, height=px(26))
        self.font = Font(self, family=TYPE, size=10)
        self.show(shortcut)

    def show(self, shortcut):
        self.delete("all")
        x, cache = 0, self._root().theme["key"]
        for part in shortcut.split("+"):
            width = self.font.measure(part) + px(16)
            if width not in cache:
                cap = rounded(width, px(26), px(7), INK)
                cap.alpha_composite(rounded(width - px(2), px(22), px(6), FIELD), px(1, 1))
                cache[width] = ImageTk.PhotoImage(flatten(cap, PAGE), master=self._root())
            self.create_image(x, 0, image=cache[width], anchor="nw")
            self.create_text(x + width // 2, px(13), text=part, font=self.font, fill=INK)
            x += width + px(4)
        self.configure(width=x - px(4))


class ScrollPage(tk.Canvas):
    """A vertically scrolling page with eased wheel movement."""

    def __init__(self, parent, width=1040):
        super().__init__(parent, background=PAGE, highlightthickness=0, borderwidth=0, yscrollincrement=1)
        bar = ttk.Scrollbar(parent, command=self.jump)
        self.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.pack(side="left", fill="both", expand=True)
        self.page = ttk.Frame(self, padding=px(44, 0, 34, 8))
        self.target, self.cancel = 0.0, None
        item = self.create_window(0, 0, window=self.page, anchor="nw")
        self.page.bind("<Configure>", lambda _event: self.configure(scrollregion=self.bbox("all")))
        self.bind("<Configure>", lambda event: self.itemconfigure(item, width=min(event.width, px(width))))

    def jump(self, *arguments):
        self.stop()
        self.yview(*arguments)

    def stop(self):
        if self.cancel:
            self.cancel()
        self.cancel = None

    def wheel(self, delta):
        height = max(1, self.page.winfo_height())
        limit = max(0, height - self.winfo_height())
        start = self.canvasy(0)
        origin = self.target if self.cancel else start
        self.target = min(limit, max(0, origin - delta / 120 * px(72)))
        self.stop()
        target = self.target

        def done():
            self.cancel = None
        cancel = animate(self, 180, lambda progress: self.yview_moveto((start + (target - start) * progress) / height), done)
        self.cancel = cancel if start != target and motion_enabled() else None


class Pages(ttk.Frame):
    """Stacked pages, driven by a Navigation row. Hidden pages are unmapped."""

    def __init__(self, parent):
        super().__init__(parent)
        self.items, self.current, self.laid_out = [], None, set()
        self.flow = None  # Runs a page change as a transition.
        self.navigation = None
        self.on_select = lambda page: None

    def add(self, page, title, group=""):
        """Pages with the same group share one place in the navigation."""
        self.items.append((page, title, group))

    def tabs(self):
        return [page for page, _title, _group in self.items]

    def select(self, page):
        page = self.tabs()[page] if isinstance(page, int) else page
        if page is self.current:
            return
        previous, self.current = self.current, page
        self.laid_out.add(page)
        focused = self.focus_get_safe()
        if previous is not None:
            if focused is not None and str(focused).startswith(str(previous) + "."):
                self.navigation.take_focus()  # A hidden editor must not keep receiving keys or dictation.
        self.navigation.move(page)

        def change():
            if previous is not None:
                previous.place_forget()
            self.on_select(page)
            page.place(x=0, y=0, relwidth=1, relheight=1)
        if self.flow and previous is not None:
            self.flow.run(self.master, change, 1 if self.tabs().index(page) > self.tabs().index(previous) else -1,
                          str(previous), str(page))
        else:
            change()

    def prepare(self):
        """Lay out one page that was never opened, below the current one, so its first visit is quicker. False when none is left."""
        page = next((page for page in self.tabs() if page not in self.laid_out), None)
        if page is None:
            return False
        self.laid_out.add(page)
        page.place(x=0, y=0, relwidth=1, relheight=1)
        page.lower()
        self.update_idletasks()
        page.place_forget()
        return True

    def focus_get_safe(self):
        try:
            return self.focus_get()
        except KeyError:  # Tk's own combobox popups have no Python widget.
            return None


class Navigation(tk.Canvas):
    """A row of page names with a line under the chosen one; arrow keys move it."""

    def __init__(self, parent, pages, group=None):
        """The main row, or the row inside one group."""
        super().__init__(parent, height=px(38), background=PAGE, highlightthickness=0, borderwidth=0, takefocus=1, cursor="hand2")
        self.pages, self.entries, self.group = pages, {}, group
        for page, title, name in pages.items:
            if group is None or name == group:
                self.entries.setdefault(name if group is None and name else title, []).append(page)
        plain, strong = Font(self, family=SANS, size=10), Font(self, family=STRONG, size=10)
        self.fonts, self.places, self.labels, x = (plain, strong), [], [], px(8)
        for title in self.entries:
            width = strong.measure(title)
            self.places.append((x, x + width))
            self.labels.append(self.create_text(x, px(16), text=title, font=plain, fill=SOFT, anchor="w"))
            x += width + px(26)
        self.configure(width=x - px(16))
        self.line = self.create_line(0, 0, 0, 0, fill=INK, width=px(3))
        self.ring = self.create_rectangle(0, 0, 0, 0, outline=GREEN, width=px(2), state="hidden")
        self.current, self.quiet = None, False
        if group is None:
            pages.navigation = self
        self.bind("<Motion>", lambda event: self.point(self.at(event.x)))
        self.bind("<Leave>", lambda _event: self.point(None))
        self.bind("<Button-1>", self.click)
        self.bind("<Left>", lambda _event: self.step(-1))
        self.bind("<Right>", lambda _event: self.step(1))
        self.bind("<FocusIn>", self.focused)
        self.bind("<FocusOut>", lambda _event: self.itemconfigure(self.ring, state="hidden"))

    def at(self, x):
        return next((index for index, (left, right) in enumerate(self.places) if left - px(12) <= x < right + px(12)), None)

    def point(self, index):
        for number, label in enumerate(self.labels):
            self.itemconfigure(label, fill=INK if number in (index, self.current) else SOFT)

    def click(self, event):
        index = self.at(event.x)
        if index is not None:
            pages = list(self.entries.values())[index]
            if self.pages.current not in pages:
                self.pages.select(pages[0])

    def take_focus(self):
        """Receive focus from a page that is closing, without drawing a keyboard ring for a mouse click."""
        self.quiet = True
        self.focus_set()

    def focused(self, _event):
        self.itemconfigure(self.ring, state="hidden" if self.quiet else "normal")
        self.quiet = False

    def step(self, amount):
        """Go to the next page, including those inside a group."""
        self.itemconfigure(self.ring, state="normal")
        pages = self.pages.tabs()
        self.pages.select(pages[(pages.index(self.pages.current) + amount) % len(pages)])
        return "break"

    def move(self, page):
        index = next(number for number, pages in enumerate(self.entries.values()) if page in pages)
        if index == self.current:
            return
        left, right = self.places[index]
        self.current = index
        for number, label in enumerate(self.labels):
            self.itemconfigure(label, font=self.fonts[number == index], fill=INK if number == index else SOFT)
        self.coords(self.ring, left - px(7), px(2), right + px(7), px(36))
        self.coords(self.line, left, px(30), right, px(30))
        self.update_idletasks()  # The click is answered before anything slower begins.


def bar_amplitude(level, weight, index, moment):
    """The macOS waveform curve: silence is flat, quiet speech still moves."""
    level = max(level, 0.0) if math.isfinite(level) else 0.0
    base = min(level * weight, 1.0)
    wave = (.5 + .5 * math.sin(moment * 6.2 - index * .78)) * .22 + (.5 + .5 * math.sin(moment * 3.1 + index * .5)) * .06
    return min(base * (.74 + wave) + (1 - base) * (.04 + wave * .28) * min(level / .1, 1.0), 1.0)


class Mark(tk.Canvas):
    """The Notype bars and name."""

    def __init__(self, parent, ground=PAGE, color=GREEN):
        self.photo = ImageTk.PhotoImage(lettering("notype", px(27), color, ground), master=parent)
        super().__init__(parent, width=px(30) + self.photo.width(), height=px(38), background=ground, highlightthickness=0, borderwidth=0)
        for index, height in enumerate(REST):
            x, half = px(3) + index * px(5), height * px(9)
            self.create_line(x, px(19) - half, x, px(19) + half, width=px(3), capstyle="round", fill=color)
        self.create_image(px(28), px(3), image=self.photo, anchor="nw")


REST = (.3, .62, 1, .62, .3)
WEIGHTS = (1.2, 2.1, 2.9, 2.1, 1.2)
WORDS = {"recording": "I'm\n*listening.*", "processing": "Got it.\n*Typing.*"}


def keyboard(parts, room, down=False):
    """The shortcut as large tilted keys that fit the room. Returns the image and the middle of the last key's face."""
    zoom, size = 2, min(px(150), room[1] * .8)
    font = ImageFont.truetype(str(resource_path("Fonts/SpecialElite-Regular.ttf")), round(size * .2 * zoom))
    widths = [max(size, font.getlength(part) / zoom + size * .3) for part in parts]
    gap = size * .1
    total = sum(widths) + gap * (len(parts) - 1)
    if total > room[0] * .95:
        return keyboard(parts, (room[0], room[1] * room[0] * .94 / total), down) if room[1] > 20 else (Image.new("RGB", (1, 1), PAGE), (0, 0), 1)
    margin, depth, height = size * .12, size * .06, size * .94
    whole = Image.new("RGB", (round((total + 2 * margin) * zoom), round((height + depth + 2 * margin) * zoom)), PAGE)
    draw, x = ImageDraw.Draw(whole), margin
    sink = depth * .75 if down else 0
    for index, (part, width) in enumerate(zip(parts, widths)):
        last = index == len(parts) - 1
        face, side, ink = (GREEN, "#02342e", FIELD) if last else (FIELD, INK, INK)
        corner = size * .15 * zoom
        draw.rounded_rectangle([v * zoom for v in (x, margin + sink, x + width, margin + height + depth)], corner, side)
        draw.rounded_rectangle([v * zoom for v in (x, margin + sink, x + width, margin + height + sink)], corner, face, side, round(size * .014 * zoom))
        draw.text(((x + size * .13) * zoom, (margin + height * .86 + sink) * zoom), part, ink, font, anchor="ls")
        x += width + gap
    angle = math.radians(4)
    across, up = x - gap - widths[-1] / 2 - whole.width / zoom / 2, margin + height * .36 + sink - whole.height / zoom / 2
    image = whole.rotate(4, Image.Resampling.BILINEAR, expand=True, fillcolor=PAGE).reduce(zoom)
    return image, (image.width / 2 + across * math.cos(angle) + up * math.sin(angle),
                   image.height / 2 - across * math.sin(angle) + up * math.cos(angle)), size


class Hero(tk.Canvas):
    """What to do, in large type, beside the keys that do it. While recording, the keys go down and the bars follow the voice."""

    def __init__(self, parent, status, detail):
        super().__init__(parent, height=px(300), width=1, background=PAGE, highlightthickness=0, borderwidth=0)
        self.shortcut, self.hint, self.verb = [""], "", "Hold"
        self.variables, self.state, self.heights, self.shown = (status, detail), "ready", list(REST), None
        self.words = self.create_image(px(38), 0, anchor="nw")
        self.keys = self.create_image(0, 0, anchor="ne")
        self.bars = [self.create_line(0, 0, 0, 0, capstyle="round", fill=FIELD) for _ in REST]
        self.lines = [self.create_text(px(44), 0, anchor="sw", font=font, fill=color) for font, color in (((STRONG, 11), INK), ((SANS, 10), SOFT))]
        self.note = self.create_text(0, 0, anchor="se", justify="right", font=(SANS, 9), fill=SOFT)
        self.pending = self.drawn = None
        self.bind("<Configure>", lambda _event: self.later())
        for variable in self.variables:
            variable.trace_add("write", lambda *_: self.write())

    def show(self, hold, toggle, paste):
        """Use the shortcut that is switched on, and mention the others."""
        off = "Disabled"
        self.verb = "Hold" if hold != off else "Tap"
        self.shortcut = (hold if hold != off else toggle if toggle != off else "Notype").split("+")
        others = [("Hands-free", toggle if hold != off else off), ("Paste again", paste)]
        self.hint = "\n".join(f"{name}  {keys.replace('+', ' + ')}" for name, keys in others if keys != off)
        self.later()

    def later(self):
        """Redraw once the window has stopped changing size."""
        if self.pending is not None:
            self.after_cancel(self.pending)
        self.pending = self.after(60 if hasattr(self, "photos") else 1, self.arrange)

    def arrange(self):
        self.pending = None
        width, height = self.winfo_width(), self.winfo_height()
        if width < px(200):
            return
        room = height - px(52)
        drawn = width, height, self.verb, *self.shortcut
        if drawn == self.drawn:
            self.write()
            self.draw(self.state)
            return
        self.drawn = drawn
        size = round(min(room / 2.02, width * .12))
        words = {"ready": f"{self.verb} it.\n*Say it.*", **WORDS}
        self.photos = {state: ImageTk.PhotoImage(lettering(text, size, accent=GREEN), master=self) for state, text in words.items()}
        left = max(photo.width() for photo in self.photos.values()) + px(70)
        self.caps = {}
        for down in (False, True):
            image, middle, key = keyboard(self.shortcut, (width - left - px(44), room), down)
            self.caps[down] = ImageTk.PhotoImage(image, master=self), middle
        self.key = key
        self.corner = width - px(40) - image.width, max(0, (room - image.height) // 2)
        self.coords(self.words, px(38), max(0, (room - self.photos["ready"].height()) // 2))
        self.coords(self.keys, width - px(40), self.corner[1])
        self.coords(self.note, width - px(44), height - px(8))
        self.itemconfigure(self.note, text=self.hint)
        self.shown = None
        self.write()
        self.draw(self.state)

    def write(self):
        room = max(px(200), self.winfo_width() - px(330))
        bottom = self.winfo_height() - px(8)
        for item, variable in zip(reversed(self.lines), reversed(self.variables)):
            self.itemconfigure(item, text=variable.get(), width=room)
            self.coords(item, px(44), bottom)
            bottom = (self.bbox(item) or (0, bottom))[1] - px(1)

    def draw(self, state, level=0.0):
        if self.pending is not None or not hasattr(self, "photos"):
            self.state = state
            return
        if state == self.shown == "ready" and all(abs(a - b) < .01 for a, b in zip(self.heights, REST)):
            return
        photo, middle = self.caps[state == "recording"]
        if state != self.shown:
            self.itemconfigure(self.words, image=self.photos[state])
            self.itemconfigure(self.keys, image=photo)
        self.state = self.shown = state
        moment = time.monotonic()
        for index, bar in enumerate(self.bars):
            if state == "recording":
                goal = bar_amplitude(level, WEIGHTS[index], index, moment)
            elif state == "processing" and motion_enabled():
                goal = .25 + .6 * (.5 + .5 * math.sin(moment * 7 - index * .9))
            else:
                goal = REST[index]
            self.heights[index] += (goal - self.heights[index]) * .4
            x = self.corner[0] + middle[0] + (index - 2) * self.key * .1
            y, half = self.corner[1] + middle[1], self.key * (.01 + self.heights[index] * .17)
            y -= (index - 2) * self.key * .007  # The keys are tilted.
            self.coords(bar, x - half * .07, y - half, x + half * .07, y + half)
            self.itemconfigure(bar, width=self.key * .055)


class Said(tk.Canvas):
    """What was said earlier, newest first. A click shows a row, its pill copies it; so do Enter and Ctrl+C."""

    def __init__(self, parent, show, copy):
        super().__init__(parent, background=NIGHT, highlightthickness=0, borderwidth=0, height=1, width=1, takefocus=1, yscrollincrement=1)
        self.show, self.copy = show, copy
        self.rows, self.current, self.chosen, self.pointed = [], 0, None, None
        self.row, self.copied = px(46), None
        self.font, self.small, self.strong = Font(self, family=SANS, size=11), Font(self, family=SANS, size=9), Font(self, family=STRONG, size=9)
        self.bind("<Configure>", lambda _event: self.arrange())
        self.bind("<Motion>", lambda event: self.point(self.at(event.y)))
        self.bind("<Leave>", lambda _event: self.point(None))
        self.bind("<Button-1>", self.click)
        self.bind("<MouseWheel>", lambda event: self.yview_scroll(round(-event.delta / 120 * self.row), "units"))
        self.bind("<Up>", lambda _event: self.step(-1))
        self.bind("<Down>", lambda _event: self.step(1))
        self.bind("<Return>", lambda _event: self.chosen is not None and self.open(self.chosen))
        self.bind("<Control-c>", lambda _event: self.chosen is not None and self.take(self.chosen))
        self.bind("<FocusIn>", lambda _event: self.step(0))
        self.bind("<FocusOut>", lambda _event: self.choose(None))

    def fill(self, rows):
        """Rows are (text, where and when). The newest one starts out shown above the list."""
        self.rows, self.current, self.chosen, self.copied = list(rows), 0, None, None
        self.yview_moveto(0)
        self.arrange()

    def others(self):
        return [index for index in range(len(self.rows)) if index != self.current]

    def at(self, y):
        place, others = int(self.canvasy(y)) // self.row, self.others()
        return others[place] if 0 <= place < len(others) else None

    def point(self, index):
        if index != self.pointed:
            self.pointed = index
            self.configure(cursor="" if index is None else "hand2")
            self.arrange()

    def choose(self, index):
        self.chosen = index
        self.arrange()

    def step(self, amount):
        others = self.others()
        if others:
            place = others.index(self.chosen) + amount if self.chosen in others else 0
            place = max(0, min(len(others) - 1, place))
            self.choose(others[place])
            top, height = place * self.row, max(1, len(others) * self.row)
            if top < self.canvasy(0):
                self.yview_moveto(top / height)
            elif top + self.row > self.canvasy(self.winfo_height()):
                self.yview_moveto((top + self.row - self.winfo_height()) / height)
        return "break"

    def click(self, event):
        index = self.at(event.y)
        if index is not None:
            self.take(index) if event.x > self.winfo_width() - px(72) else self.open(index)

    def open(self, index):
        self.current, self.chosen, self.copied = index, None, None
        self.show(index)
        self.arrange()

    def take(self, index):
        self.copy(self.rows[index][0])
        self.copied = index
        self.arrange()
        self.after(1400, self.settle)

    def settle(self):
        self.copied = None
        self.arrange()

    def arrange(self):
        width, row = self.winfo_width(), self.row
        self.delete("all")
        for place, index in enumerate(self.others()):
            text, meta = self.rows[index]
            y = place * row
            self.create_line(0, y, width, y, fill=NIGHT_LINE)
            right, middle = width - px(72), y + row // 2
            label = "Copied" if index == self.copied else "Copy"
            lit = index in (self.pointed, self.chosen, self.copied)
            self.create_line(right + px(20), middle, width - px(14), middle, width=px(26), capstyle="round", fill=MINT if lit else NIGHT_LINE)
            self.create_text(right + px(39), middle, text=label, font=self.strong, fill=INK if lit else NIGHT_TEXT)
            self.create_text(right - px(6), middle, text=meta, font=self.small, fill=NIGHT_SOFT, anchor="e")
            room = right - px(28) - self.small.measure(meta)
            line = text.replace("\n", " ")[:300]
            if self.font.measure(line) > room:
                fits = bisect.bisect_right(range(len(line)), room, key=lambda length: self.font.measure(line[:length] + "…")) - 1
                line = line[:max(0, fits)] + "…"
            self.create_text(0, middle, text=line, font=self.font, fill=NIGHT_TEXT, anchor="w")
            if index == self.chosen:
                self.create_rectangle(px(1), y + px(2), width - px(1), y + row - px(1), outline=AMBER, width=px(2))
        self.configure(scrollregion=(0, 0, width, max(len(self.others()) * row, self.winfo_height())))

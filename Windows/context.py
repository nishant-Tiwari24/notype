"""Best-effort UI Automation context and guarded original-field activation."""

from dataclasses import dataclass, field, replace
import base64
from concurrent.futures import Future
import hashlib
import io
import threading
import time

from filenames import found_in
from provider import TEXT_ONLY_MODELS, ProviderError, summarize_context
from routing import EDITORS
from windows_input import (NativeField, activate_window, continues, focused_target, native_char_bounds,
                           native_field, native_password, user32, window_metadata)


FIELD_LIMIT = 20_000


@dataclass(frozen=True)
class Snapshot:
    target: tuple | None = None
    identity: tuple | None = None
    selected: str = ""
    nearby: str = ""
    password: bool = False
    fingerprint: str = ""
    native: NativeField | None = None
    image: str = ""
    terminal: bool = False
    title: str = field(default="", compare=False, repr=False)  # Where dictation began; kept in memory only.
    place: str = ""  # The kind of app, one of routing.PLACES.
    summary: object = field(default=None, compare=False, repr=False)  # A Future, while a screenshot is summarized.
    files: list = field(default_factory=list, compare=False, repr=False)  # File names on screen, filled in while the user speaks.
    control: object = field(default=None, compare=False, repr=False)


def control_fingerprint(pattern, selected_range, uia):
    document = pattern.DocumentRange
    full = document.GetText(32001)
    if len(full) > 32000:
        return ""
    prefix = document.Clone()
    if not prefix.MoveEndpointByRange(uia.TextPatternRangeEndpoint.End, selected_range,
                                     uia.TextPatternRangeEndpoint.Start, waitTime=0):
        return ""
    offset = len(prefix.GetText(32001))
    length = len(selected_range.GetText(32001))
    return hashlib.sha256(f"{offset}:{length}:{full}".encode()).hexdigest()


def warm_up():
    """Ask Windows about the focused field once, because the first time takes a quarter of a second. The answer is not used."""
    try:
        import uiautomation as uia
        with uia.UIAutomationInitializerInThread():
            uia.GetFocusedControl()
    except Exception:
        pass


def capture(target, context=False, edit=False, original=False, retain_control=False):
    if not target or focused_target() != target:
        return Snapshot(target)
    if native_password(target):
        return Snapshot(target, password=True)
    native = native_field(target) if original or edit or context else None
    native_bounds = native_char_bounds(native[1], native[0].selection, native[0].richedit) if native else None
    selected_native = ""
    if native and edit and native_bounds is not None:
        start, end = native_bounds
        selected_native = native[1][start:end]
        if len(selected_native) > 8000:
            selected_native = ""
    try:
        import uiautomation as uia
        with uia.UIAutomationInitializerInThread():
            control = uia.GetFocusedControl()
            if not control:
                return Snapshot(target, selected=selected_native, native=native[0] if native else None)
            identity = tuple(control.GetRuntimeId())
            if control.IsPassword:
                return Snapshot(target, identity, password=True)
            selected = selected_native
            nearby = ""
            fingerprint = ""
            if context or edit or original:
                pattern = control.GetPattern(uia.PatternId.TextPattern)
                if pattern:
                    ranges = pattern.GetSelection()
                    if ranges:
                        selected_range = ranges[0]
                        if edit:
                            selected = selected_range.GetText(8001)
                            if len(selected) > 8000:
                                selected = ""
                        if context or original or edit:
                            nearby_range = selected_range.Clone()
                            nearby_range.MoveEndpointByUnit(uia.TextPatternRangeEndpoint.Start,
                                                            uia.TextUnit.Character, -800, waitTime=0)
                            nearby_range.MoveEndpointByUnit(uia.TextPatternRangeEndpoint.End,
                                                            uia.TextUnit.Character, 800, waitTime=0)
                            local_text = nearby_range.GetText(1600)
                            if original or edit:
                                fingerprint = control_fingerprint(pattern, selected_range, uia)
                            if context:
                                nearby = local_text
                if context:
                    if not nearby and native and native_bounds is not None:
                        start = native_bounds[0]
                        nearby = native[1][max(0, start - 800):start + 800]
                    app, title = window_metadata(target)
                    nearby = f"Application: {app}\nWindow: {title}\nField: {control.Name[:200]}\nNearby text: {nearby}"
            if focused_target() != target:
                return Snapshot(target)
            return Snapshot(target, identity, selected, nearby, fingerprint=fingerprint,
                            native=native[0] if native else None, control=control if retain_control else None)
    except Exception:
        # Some apps expose no UI Automation provider or become unavailable.
        return Snapshot(target, selected=selected_native, native=native[0] if native else None)


def field_text(target):
    """The focused field's text for learning corrections, or None when it is protected, long or no longer focused."""
    if not target or focused_target() != target or native_password(target):
        return None
    native = native_field(target)
    if native:
        return native[1]
    try:
        import uiautomation as uia
        with uia.UIAutomationInitializerInThread():
            control = uia.GetFocusedControl()
            if not control or control.IsPassword:
                return None
            pattern = control.GetPattern(uia.PatternId.TextPattern)
            if pattern:
                text = pattern.DocumentRange.GetText(FIELD_LIMIT + 1)
            else:
                pattern = control.GetPattern(uia.PatternId.ValuePattern)
                text = pattern.Value if pattern else ""
            # shortcut: long documents are skipped, read around the caret if learning is wanted there.
            return text if 0 < len(text) <= FIELD_LIMIT and focused_target() == target else None
    except Exception:
        return None


def select_text(target, text):
    """Select the text Notype inserted in the focused field, only if it is still there exactly. Returns whether it is selected."""
    if not text or not target or focused_target() != target or native_password(target):
        return False

    def same(part):  # Fields report line breaks in different ways.
        return part.GetText(2 * len(text) + 1).replace("\r\n", "\n").replace("\r", "\n") == text.replace("\r\n", "\n")

    try:
        import uiautomation as uia
        start, end, character = uia.TextPatternRangeEndpoint.Start, uia.TextPatternRangeEndpoint.End, uia.TextUnit.Character
        with uia.UIAutomationInitializerInThread():
            control = uia.GetFocusedControl()
            pattern = None if not control or control.IsPassword else control.GetPattern(uia.PatternId.TextPattern)
            if not pattern:
                return False
            whole = pattern.DocumentRange.GetText(FIELD_LIMIT + 1)
            selection, found = pattern.GetSelection(), None
            if len(whole) > FIELD_LIMIT:
                return False
            if selection:  # Right before the caret, where inserting left it.
                near = selection[0].Clone()
                near.MoveEndpointByRange(start, near, end, waitTime=0)
                near.MoveEndpointByUnit(start, character, -len(text), waitTime=0)
                found = near if same(near) else None
            for line_break in ("\n", "\r", "\r\n") if found is None else ():
                shown = text.replace("\r\n", "\n").replace("\n", line_break)
                if whole.count(shown) == 1:
                    found = pattern.DocumentRange.FindText(shown, False, False)
                    break
            if not found or not same(found):
                return False
            following = found.Clone()
            following.MoveEndpointByRange(start, found, end, waitTime=0)
            following.MoveEndpointByUnit(end, character, 1, waitTime=0)
            if continues(text, following.GetText(1)):
                return False
            found.Select(waitTime=0)
            chosen = pattern.GetSelection()
            return bool(chosen and same(chosen[0]) and focused_target() == target)
    except Exception:
        return False


def strayed(original):
    """True when the user has moved to another window, tab or conversation since dictation began."""
    current = focused_target()
    if not original.target or not current:
        return False
    if current[0] != original.target[0]:
        return True
    # Titles change by themselves and some apps renew their fields, so one window needs both signs.
    if not original.title or window_metadata(current)[1] == original.title:
        return False
    identity = capture(current).identity
    return bool(original.identity and identity and identity != original.identity)


def insertion_target(original, edit, original_field):
    current = focused_target()
    if not current:
        return None
    snapshot = capture(current, edit=edit, original=original_field)
    if snapshot.password:
        return None
    if original_field or edit:
        if original.native and snapshot.native == original.native and original.target == snapshot.target:
            return current
        if (not original.identity or original.target != snapshot.target
                or original.identity != snapshot.identity):
            return None
        if edit and original.selected != snapshot.selected:
            return None
        if (original_field or edit) and (not original.fingerprint or original.fingerprint != snapshot.fingerprint):
            return None
    return current


def reactivate_original(snapshot, control, edit=False):
    """Focus a confirmed unchanged starting field, preserving the previous window for restoration."""
    if not snapshot.target or snapshot.password:
        return None, None
    unchanged = False
    if snapshot.native:
        state = native_field(snapshot.target)
        unchanged = bool(state and state[0] == snapshot.native)
    elif control is not None and snapshot.fingerprint:
        try:
            import uiautomation as uia
            if tuple(control.GetRuntimeId()) != snapshot.identity or control.IsPassword:
                return None, None
            pattern = control.GetPattern(uia.PatternId.TextPattern)
            ranges = pattern.GetSelection() if pattern else []
            unchanged = bool(ranges and control_fingerprint(pattern, ranges[0], uia) == snapshot.fingerprint)
        except Exception:
            return None, None
    if not unchanged:
        return None, None
    previous = user32.GetForegroundWindow()
    if not activate_window(snapshot.target[0]):
        return None, None
    try:
        if control is not None and focused_target() != snapshot.target:
            control.SetFocus()
        target = insertion_target(snapshot, edit, True)
        if target:
            return target, previous if previous != target[0] else None
    except Exception:
        pass
    if user32.GetForegroundWindow() == snapshot.target[0] and previous != snapshot.target[0]:
        activate_window(previous)
    return None, None


def capture_image(snapshot, max_dimension, desktop_fallback=False):
    """Capture a user-authorized active window entirely in memory."""
    if not snapshot.target or not snapshot.identity or snapshot.password or focused_target() != snapshot.target:
        return ""
    try:
        from PIL import ImageGrab
        try:
            image = ImageGrab.grab(window=snapshot.target[0])
        except OSError:
            if not desktop_fallback or focused_target() != snapshot.target:
                return ""
            image = ImageGrab.grab(all_screens=True)
        if focused_target() != snapshot.target:
            return ""
        image.thumbnail((max_dimension, max_dimension))
        buffer = io.BytesIO()
        image.convert("RGB").save(buffer, format="JPEG", quality=78)
        return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
    except (OSError, ValueError, TypeError):
        return ""


def visible_files(target, files, seconds=1.5, limit=1500):
    """Add the file names in an editor's title, tabs and file list. Nothing waits for this, and it stops when its time is up."""
    files += found_in(window_metadata(target)[1])
    try:
        import uiautomation as uia
        with uia.UIAutomationInitializerInThread():
            window = uia.ControlFromHandle(target[0])
            deadline = time.monotonic() + seconds  # Starting UI Automation for the first time is not counted.
            for count, (control, _depth) in enumerate(uia.WalkControl(window, maxDepth=40)):
                if count >= limit or time.monotonic() > deadline:
                    return
                if control.ControlType in (uia.ControlType.TabItemControl, uia.ControlType.TreeItemControl, uia.ControlType.ListItemControl):
                    files += found_in(control.Name)
    except Exception:
        return  # Names are a help, never a requirement.


class ContextTask:
    """Collect optional context concurrently with microphone recording."""

    def __init__(self, initial, settings, key=""):
        self.initial = initial
        self.key = key
        self.settings = settings
        self.value = initial
        self.summary = None
        self.files = []
        self.done = threading.Event()
        threading.Thread(target=self.collect, daemon=True).start()

    def collect(self):
        try:
            settings = self.settings
            result = capture(self.initial.target, settings.context, settings.edit_mode, settings.original_field)
            if result.target != self.initial.target or (self.initial.identity and result.identity != self.initial.identity):
                return
            if settings.vision_context and (settings.cleanup_url, settings.context_model) not in TEXT_ONLY_MODELS:
                image = capture_image(result, settings.context_dimension, settings.desktop_fallback)
                if image:
                    # Summarize while the user is still speaking.
                    self.summary = Future()
                    result = replace(result, image=image, summary=self.summary)
            if settings.context and not result.password and window_metadata(result.target)[0].lower() in EDITORS:
                result = replace(result, files=self.files)
                threading.Thread(target=visible_files, args=(result.target, self.files), daemon=True).start()
            self.value = result
        finally:
            self.done.set()
        if self.summary:
            try:
                self.summary.set_result(summarize_context(result.image, result.nearby, self.key, settings.cleanup_url,
                                                          settings.context_model, settings.context_prompt))
            except ProviderError as error:
                self.summary.set_exception(error)
            except Exception:
                self.summary.set_exception(ProviderError("The screenshot could not be read."))

    def resolve(self):
        self.done.wait(2)
        return self.value

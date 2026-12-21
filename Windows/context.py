"""Best-effort text context via Windows UI Automation (no screenshots)."""

from dataclasses import dataclass
import hashlib

from windows_input import NativeField, focused_target, native_field


@dataclass(frozen=True)
class Snapshot:
    target: tuple | None = None
    identity: tuple | None = None
    selected: str = ""
    nearby: str = ""
    password: bool = False
    fingerprint: str = ""
    native: NativeField | None = None


def capture(target, context=False, edit=False, original=False):
    if not target or focused_target() != target:
        return Snapshot(target)
    native = native_field(target) if original or edit or context else None
    selected_native = ""
    if native and edit:
        start, end = native[0].selection
        selected_native = native[1].encode("utf-16-le")[start * 2:end * 2].decode("utf-16-le", errors="replace")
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
                                                            uia.TextUnit.Character, -800)
                            nearby_range.MoveEndpointByUnit(uia.TextPatternRangeEndpoint.End,
                                                            uia.TextUnit.Character, 800)
                            local_text = nearby_range.GetText(1600)
                            if original or edit:
                                fingerprint = hashlib.sha256(local_text.encode()).hexdigest()
                            if context:
                                nearby = local_text
                if context:
                    if not nearby and native:
                        start = native[0].selection[0]
                        nearby = native[1][max(0, start - 800):start + 800]
                    nearby = f"Field: {control.Name[:200]}\nNearby text: {nearby}"
            if focused_target() != target:
                return Snapshot(target)
            return Snapshot(target, identity, selected, nearby, fingerprint=fingerprint,
                            native=native[0] if native else None)
    except Exception:
        # Some apps expose no UI Automation provider or become unavailable.
        return Snapshot(target, selected=selected_native, native=native[0] if native else None)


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
        if (original_field or edit) and original.fingerprint and original.fingerprint != snapshot.fingerprint:
            return None
    return current

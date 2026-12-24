//! Pure parsing/classification of Windows shortcut combinations.
//!
//! Config stores shortcuts as text (`"CTRL+space"`, the same spelling
//! the Linux port uses), e.g. hold = `CTRL+ALT+space`,
//! toggle = `CTRL+space` (press once to start, press again to stop).
//! Windows keyboards have no `Fn` key event (the Fn key is handled inside
//! the keyboard and never reaches Windows), so a two-key combination is
//! the shortest usable shortcut.
//!
//! This module is platform-independent and unit-tested: it turns a raw
//! key event plus modifier snapshot into [`crate::shortcuts::Event`]s for
//! the existing `Session` reducer, and decides whether the physical key
//! should be swallowed so it does not type into the focused app.

use crate::shortcuts::Event;

/// One parsed combination: required modifiers plus a Win32 virtual-key code.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Combo {
    pub ctrl: bool,
    pub alt: bool,
    pub shift: bool,
    pub vk: u32,
}

/// A raw key event as delivered by the low-level hook (modifiers are a
/// snapshot taken at event time via `GetAsyncKeyState`).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct RawKey {
    pub vk: u32,
    pub ctrl: bool,
    pub alt: bool,
    pub shift: bool,
    pub down: bool,
}

fn key_code(token: &str) -> Option<u32> {
    // Win32 virtual-key codes. Letters/digits map directly; named keys are
    // the subset useful for a dictation shortcut.
    match token {
        "space" => Some(0x20),
        "enter" | "return" => Some(0x0D),
        "tab" => Some(0x09),
        "esc" | "escape" => Some(0x1B),
        "backspace" => Some(0x08),
        "capslock" => Some(0x14),
        "ins" | "insert" => Some(0x2D),
        "del" | "delete" => Some(0x2E),
        "home" => Some(0x24),
        "end" => Some(0x23),
        "pageup" => Some(0x21),
        "pagedown" => Some(0x22),
        "up" => Some(0x26),
        "down" => Some(0x28),
        "left" => Some(0x25),
        "right" => Some(0x27),
        _ => {
            if token.len() == 1 {
                let c = token.as_bytes()[0];
                if c.is_ascii_alphabetic() {
                    // Tokens arrive lowercased; VK codes for letters are
                    // the uppercase ASCII codes ('A'..='Z' = 0x41..=0x5A).
                    return Some(u32::from(c.to_ascii_uppercase()));
                }
                if c.is_ascii_digit() {
                    return Some(u32::from(c));
                }
                return None;
            }
            if let Some(rest) = token.strip_prefix('f') {
                if let Ok(n) = rest.parse::<u32>() {
                    if (1..=24).contains(&n) {
                        return Some(0x70 + n - 1); // VK_F1..VK_F24
                    }
                }
            }
            None
        }
    }
}

/// Parse `"CTRL+ALT+SHIFT+space"` (case-insensitive, order-free modifiers,
/// exactly one non-modifier key). Modifiers are required *exactly* for
/// key-down matching (see [`classify`]).
pub fn parse(text: &str) -> crate::Result<Combo> {
    let mut combo = Combo {
        ctrl: false,
        alt: false,
        shift: false,
        vk: 0,
    };
    let mut seen_key = false;
    for part in text
        .split('+')
        .map(|p| p.trim().to_lowercase())
        .filter(|p| !p.is_empty())
    {
        match part.as_str() {
            "ctrl" | "control" => combo.ctrl = true,
            "alt" => combo.alt = true,
            "shift" => combo.shift = true,
            _ => {
                if seen_key {
                    return Err(crate::Error::Invalid(
                        "A shortcut needs exactly one main key, e.g. CTRL+ALT+space.",
                    ));
                }
                combo.vk = key_code(&part).ok_or(crate::Error::Invalid(
                    "Unknown key in shortcut. Use a letter, digit, F-key or space/enter/tab.",
                ))?;
                seen_key = true;
            }
        }
    }
    if !seen_key {
        return Err(crate::Error::Invalid(
            "A shortcut needs a main key, e.g. CTRL+ALT+space.",
        ));
    }
    Ok(combo)
}

impl Combo {
    fn matches(&self, raw: &RawKey) -> bool {
        raw.vk == self.vk && raw.ctrl == self.ctrl && raw.alt == self.alt && raw.shift == self.shift
    }
    fn any_required_down(&self, raw: &RawKey) -> bool {
        (!self.ctrl || raw.ctrl) && (!self.alt || raw.alt) && (!self.shift || raw.shift)
    }
}

/// Classify one raw key event into reducer events plus a "swallow" flag.
///
/// Key-down matches require the exact modifier set, toggle taking
/// priority over hold (toggle is normally hold plus `Shift`). Key-up is
/// reported by virtual-key alone — `HoldUp` for the hold key, `ToggleUp`
/// for the toggle key — because users routinely release modifiers before
/// the main key; the `Session` reducer ignores ups that do not correspond
/// to an active press. Autorepeat key-downs are forwarded unchanged: the
/// reducer's `hold_down`/`toggle_down` latches already suppress them.
pub fn classify(hold: &Combo, toggle: &Combo, raw: &RawKey) -> (Vec<Event>, bool) {
    let mut events = Vec::new();
    if raw.down {
        // Plain Esc cancels an active dictation in the app, but is never
        // swallowed: the focused app still receives the Esc key.
        if raw.vk == 0x1B && !raw.ctrl && !raw.alt && !raw.shift {
            return (vec![Event::Cancel], false);
        }
        if toggle.matches(raw) {
            events.push(Event::ToggleDown);
        } else if hold.matches(raw) {
            events.push(Event::HoldDown);
        }
        let swallow = !events.is_empty();
        (events, swallow)
    } else {
        if raw.vk == hold.vk {
            events.push(Event::HoldUp);
        }
        if raw.vk == toggle.vk {
            events.push(Event::ToggleUp);
        }
        // Swallow the release only when at least one required modifier is
        // still held, i.e. this release belongs to a swallowed press and
        // should not type a stray space. A plain Space release after all
        // modifiers are up passes through untouched.
        let swallow = (raw.vk == hold.vk
            && hold.any_required_down(raw)
            && (raw.ctrl || raw.alt || raw.shift))
            || (raw.vk == toggle.vk
                && toggle.any_required_down(raw)
                && (raw.ctrl || raw.alt || raw.shift));
        (events, swallow)
    }
}

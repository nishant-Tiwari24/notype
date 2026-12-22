#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Event {
    HoldDown,
    HoldUp,
    ToggleDown,
    ToggleUp,
    /// Plain Esc (never swallowed). The app cancels an active recording or
    /// provider job on it; the `Session` reducer ignores it.
    Cancel,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Action {
    Start,
    Stop,
}
#[derive(Default)]
pub struct Session {
    holding: bool,
    hold_down: bool,
    toggled: bool,
    toggle_down: bool,
}
impl Session {
    pub fn event(&mut self, event: Event, busy: bool) -> Option<Action> {
        use Event::*;
        match event {
            ToggleUp => {
                self.toggle_down = false;
                None
            }
            ToggleDown if !self.toggle_down => {
                self.toggle_down = true;
                if busy {
                    return None;
                }
                if self.toggled {
                    self.toggled = false;
                    self.holding = false;
                    Some(Action::Stop)
                } else if self.holding {
                    self.toggled = true;
                    self.holding = false;
                    None
                } else {
                    self.toggled = true;
                    Some(Action::Start)
                }
            }
            HoldDown if !self.hold_down => {
                self.hold_down = true;
                if busy || self.holding || self.toggled {
                    return None;
                }
                self.holding = true;
                Some(Action::Start)
            }
            HoldUp => {
                self.hold_down = false;
                if self.holding {
                    self.holding = false;
                    Some(Action::Stop)
                } else {
                    None
                }
            }
            _ => None,
        }
    }
    pub fn begin_manual(&mut self) {
        self.holding = false;
        self.toggled = true;
    }
    /// End a recording without treating a held key's autorepeat as a new press.
    pub fn reset(&mut self) {
        self.holding = false;
        self.toggled = false;
    }
    /// The old portal can no longer deliver releases; a new session starts fresh.
    pub fn disconnect(&mut self) {
        *self = Self::default();
    }
}

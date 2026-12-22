//! UI Automation helpers: focused-element context, selected text,
//! password-field detection and original-field refocus.
//!
//! Everything here is best-effort: UI Automation is unavailable in some
//! apps (games, elevated processes, some Electron fields), so every entry
//! point returns `None`/`false` rather than failing. Focused-element names,
//! window titles and process names are user content — they are used only
//! for the cleanup context the user explicitly enables, never logged.

/// Snapshot of the focused UI element taken when recording starts. Used to
/// restore focus for original-field insertion and to describe the target
/// app to the cleanup provider when context-aware cleanup is enabled.
#[derive(Clone, Debug, Default)]
pub struct FocusInfo {
    /// Foreground window handle at capture time (0 when unknown).
    pub hwnd: usize,
    /// Process id of the focused element.
    pub pid: u32,
    /// Process image file name (e.g. `notepad.exe`).
    pub exe: String,
    /// Foreground window title.
    pub window_title: String,
    /// Focused element's accessible name (field label or content name).
    pub field_name: String,
    /// Focused element's class name.
    pub field_class: String,
    /// The focused element reports protected/password content.
    pub is_password: bool,
}

/// One-line description for the cleanup context, e.g.
/// `Focused app: notepad.exe — "Untitled" — field "Text editor"`.
pub fn describe(info: &FocusInfo) -> String {
    let mut parts: Vec<String> = Vec::new();
    if !info.exe.is_empty() {
        parts.push(info.exe.clone());
    }
    if !info.window_title.is_empty() {
        parts.push(format!("\"{}\"", info.window_title));
    }
    if !info.field_name.is_empty() {
        parts.push(format!("field \"{}\"", info.field_name));
    }
    if parts.is_empty() {
        return String::new();
    }
    format!("Focused app: {}", parts.join(" — "))
}

/// Capture the currently focused element. Call on a worker thread or during
/// recording start; never call while Notype's own window is focused.
pub fn focused() -> Option<FocusInfo> {
    imp::focused()
}

/// True when the currently focused element is (or sits inside) a password
/// field. Used to veto paste insertion.
pub fn password_field_focused() -> bool {
    imp::password_field_focused()
}

/// Selected text in the focused element, read through UI Automation's text
/// pattern. Returns `None` when nothing is selected or the app does not
/// expose text.
pub fn selected_text() -> Option<String> {
    imp::selected_text()
}

/// Bring the window captured in `info` back to the foreground and focus its
/// previously focused element. Returns false when the window is gone or the
/// platform refuses the activation (Windows foreground-lock rules).
pub fn activate_original(info: &FocusInfo) -> bool {
    imp::activate_original(info)
}

#[cfg(windows)]
mod imp {
    use super::FocusInfo;
    use uiautomation::patterns::UITextPattern;
    use uiautomation::UIAutomation;

    #[link(name = "user32")]
    extern "system" {
        fn GetForegroundWindow() -> usize;
        fn GetWindowTextW(hwnd: usize, buf: *mut u16, max: i32) -> i32;
        fn GetWindowTextLengthW(hwnd: usize) -> i32;
        fn GetWindowThreadProcessId(hwnd: usize, pid: *mut u32) -> u32;
        fn IsWindow(hwnd: usize) -> i32;
        fn SetForegroundWindow(hwnd: usize) -> i32;
        fn IsIconic(hwnd: usize) -> i32;
        fn ShowWindow(hwnd: usize, cmd: i32) -> i32;
    }

    #[link(name = "kernel32")]
    extern "system" {
        fn OpenProcess(access: u32, inherit: i32, pid: u32) -> usize;
        fn CloseHandle(handle: usize) -> i32;
        fn QueryFullProcessImageNameW(
            process: usize,
            flags: u32,
            buf: *mut u16,
            size: *mut u32,
        ) -> i32;
    }

    const PROCESS_QUERY_LIMITED_INFORMATION: u32 = 0x1000;
    const SW_RESTORE: i32 = 9;

    fn window_title(hwnd: usize) -> String {
        unsafe {
            let len = GetWindowTextLengthW(hwnd);
            if len <= 0 {
                return String::new();
            }
            let mut buf = vec![0u16; (len + 1) as usize];
            let n = GetWindowTextW(hwnd, buf.as_mut_ptr(), buf.len() as i32);
            if n <= 0 {
                return String::new();
            }
            String::from_utf16_lossy(&buf[..n as usize])
        }
    }

    fn exe_name(pid: u32) -> String {
        if pid == 0 {
            return String::new();
        }
        unsafe {
            let handle = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid);
            if handle == 0 {
                return String::new();
            }
            let mut buf = vec![0u16; 1024];
            let mut size = buf.len() as u32;
            let ok = QueryFullProcessImageNameW(handle, 0, buf.as_mut_ptr(), &mut size);
            CloseHandle(handle);
            if ok == 0 || size == 0 {
                return String::new();
            }
            let path = String::from_utf16_lossy(&buf[..size as usize]);
            path.rsplit(['\\', '/']).next().unwrap_or(&path).to_string()
        }
    }

    fn automation() -> Option<UIAutomation> {
        UIAutomation::new().ok()
    }

    /// Check `element` and its ancestors for password content.
    fn is_password_tree(automation: &UIAutomation, element: &uiautomation::UIElement) -> bool {
        let Ok(walker) = automation.create_tree_walker() else {
            return element.is_password().unwrap_or(false);
        };
        let mut current = element.clone();
        for _ in 0..6 {
            if current.is_password().unwrap_or(false) {
                return true;
            }
            match walker.get_parent(&current) {
                Ok(parent) => current = parent,
                Err(_) => return false,
            }
        }
        false
    }

    pub fn focused() -> Option<FocusInfo> {
        let hwnd = unsafe { GetForegroundWindow() };
        if hwnd == 0 {
            return None;
        }
        let auto = automation()?;
        let element = auto.get_focused_element().ok()?;
        let mut pid: u32 = 0;
        unsafe {
            GetWindowThreadProcessId(hwnd, &mut pid);
        }
        if pid == 0 {
            pid = element.get_process_id().unwrap_or(0);
        }
        Some(FocusInfo {
            hwnd,
            pid,
            exe: exe_name(pid),
            window_title: window_title(hwnd),
            field_name: element.get_name().unwrap_or_default(),
            field_class: element.get_classname().unwrap_or_default(),
            is_password: is_password_tree(&auto, &element),
        })
    }

    pub fn password_field_focused() -> bool {
        let Some(auto) = automation() else {
            return false;
        };
        let Ok(element) = auto.get_focused_element() else {
            return false;
        };
        is_password_tree(&auto, &element)
    }

    pub fn selected_text() -> Option<String> {
        let auto = automation()?;
        let focused = auto.get_focused_element().ok()?;
        let walker = auto.create_tree_walker().ok()?;

        let mut current = focused;
        for _ in 0..5 {
            if let Ok(pattern) = current.get_pattern::<UITextPattern>() {
                if let Ok(ranges) = pattern.get_selection() {
                    let mut combined = String::new();
                    for range in &ranges {
                        if let Ok(text) = range.get_text(-1) {
                            combined.push_str(&text);
                        }
                    }
                    let trimmed = combined.trim();
                    if !trimmed.is_empty() {
                        return Some(trimmed.to_string());
                    }
                }
            }
            current = walker.get_parent(&current).ok()?;
        }
        None
    }

    pub fn activate_original(info: &FocusInfo) -> bool {
        if info.hwnd == 0 || unsafe { IsWindow(info.hwnd) } == 0 {
            return false;
        }
        unsafe {
            if IsIconic(info.hwnd) != 0 {
                ShowWindow(info.hwnd, SW_RESTORE);
            }
            if SetForegroundWindow(info.hwnd) == 0 {
                return false;
            }
        }
        // Give the window's message loop a moment to restore focus, then
        // nudge the focused element explicitly.
        std::thread::sleep(std::time::Duration::from_millis(150));
        if let Some(auto) = automation() {
            if let Ok(element) = auto.get_focused_element() {
                let _ = element.set_focus();
            }
        }
        true
    }
}

#[cfg(not(windows))]
mod imp {
    use super::FocusInfo;

    pub fn focused() -> Option<FocusInfo> {
        None
    }
    pub fn password_field_focused() -> bool {
        false
    }
    pub fn selected_text() -> Option<String> {
        None
    }
    pub fn activate_original(_info: &FocusInfo) -> bool {
        false
    }
}

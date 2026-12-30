/* note-label: NL-SWIFT-974E */
//! Main window (eframe/egui). The UI thread owns all widget state; audio
//! stop/WAV encoding happens on stop, provider work runs on a worker
//! thread, and tray/hook/worker events are polled each frame. Closing
//! the window hides it to the tray when "run in background" is on (the
//! default), matching the macOS menu-bar / Linux close-to-background
//! behaviour; Quit from the tray menu is the real exit.

use crate::theme;
use eframe::egui;
use notype_windows::{
    audio::{devices as input_devices, Recorder},
    config::{self, Config},
    credentials, diag,
    fallback::FallbackProvider,
    history::History,
    hotkey, insertion,
    kbdhook::{new_sink, HookHandle, Sink},
    letters,
    live::Chunker,
    local_asr, pipeline,
    provider::{HttpProvider, Provider},
    recording::{wav, Lifecycle, Phase, Watchdog},
    security::{self, DesktopStore},
    shortcuts::{Action as ShortcutAction, Event as ShortcutEvent, Session},
    tray::{Action as TrayAction, Tray},
    typing_sound, uia, Error, Result,
};
use std::{
    path::PathBuf,
    sync::{
        atomic::{AtomicBool, Ordering},
        mpsc::{channel, Receiver, Sender},
        Arc,
    },
    time::{Duration, Instant},
};

enum WorkerMsg {
    Done {
        generation: u64,
        result: Result<pipeline::Outcome>,
    },
}

/// Which shortcut field is waiting for a key combination.
#[derive(Clone, Copy, PartialEq, Eq)]
enum Capture {
    Hold,
    Toggle,
}

/// Buttons pressed in the Typewriter window (it draws itself in a viewport).
#[derive(Clone, Copy, Default)]
struct TypewriterAction {
    close: bool,
    paper: bool,
    ink: bool,
    ribbon: bool,
    margin: bool,
    scale: bool,
    stamp: bool,
    flower: bool,
    lamp: bool,
    copy: bool,
    clear: bool,
    export: bool,
    export_png: bool,
    paste: bool,
    new_letter: bool,
    letters: bool,
}

/// Cached shaped text for the Typewriter page, keyed by everything that
/// affects the layout so unchanged frames reuse the galley.
struct TwGalley {
    text: String,
    wrap: f32,
    font: egui::FontId,
    color: egui::Color32,
    galley: std::sync::Arc<egui::Galley>,
}

/// Time between revealed characters: the macOS typewriter's 0.03 s/key.
const CHAR_INTERVAL: Duration = Duration::from_millis(30);
/// Most characters the typewriter reveal may emit in a single frame.
/// Keeps catch-up after a stall smooth instead of one huge burst.
const MAX_REVEAL_PER_FRAME: usize = 16;

/// One piece of live audio for the background live worker. The worker keeps
/// one HTTP client for the whole session, so chunks do not pay a new
/// connection setup each time.
struct LiveChunk {
    generation: u64,
    audio: Vec<u8>,
    join_space: bool,
    paste: bool,
}

/// Stored shortcut text for an egui key, or None for keys the parser cannot use.
fn shortcut_key_name(key: egui::Key) -> Option<&'static str> {
    use egui::Key::*;
    Some(match key {
        Space => "space",
        Enter => "enter",
        Tab => "tab",
        Escape => "esc",
        Backspace => "backspace",
        Insert => "insert",
        Delete => "delete",
        Home => "home",
        End => "end",
        PageUp => "pageup",
        PageDown => "pagedown",
        ArrowUp => "up",
        ArrowDown => "down",
        ArrowLeft => "left",
        ArrowRight => "right",
        A => "a",
        B => "b",
        C => "c",
        D => "d",
        E => "e",
        F => "f",
        G => "g",
        H => "h",
        I => "i",
        J => "j",
        K => "k",
        L => "l",
        M => "m",
        N => "n",
        O => "o",
        P => "p",
        Q => "q",
        R => "r",
        S => "s",
        T => "t",
        U => "u",
        V => "v",
        W => "w",
        X => "x",
        Y => "y",
        Z => "z",
        Num0 => "0",
        Num1 => "1",
        Num2 => "2",
        Num3 => "3",
        Num4 => "4",
        Num5 => "5",
        Num6 => "6",
        Num7 => "7",
        Num8 => "8",
        Num9 => "9",
        F1 => "f1",
        F2 => "f2",
        F3 => "f3",
        F4 => "f4",
        F5 => "f5",
        F6 => "f6",
        F7 => "f7",
        F8 => "f8",
        F9 => "f9",
        F10 => "f10",
        F11 => "f11",
        F12 => "f12",
        F13 => "f13",
        F14 => "f14",
        F15 => "f15",
        F16 => "f16",
        F17 => "f17",
        F18 => "f18",
        F19 => "f19",
        F20 => "f20",
        _ => return None,
    })
}

/// Floating recording overlay: size and top margin (logical px).
const OVERLAY_W: f32 = 560.0;
const OVERLAY_H: f32 = 56.0;
const OVERLAY_TOP: f32 = 16.0;
/// A final overlay message ("Pasted…", "Cancelled.", errors). It stays on
/// screen until the user closes it or a new dictation starts.
struct OverlayFlash {
    text: String,
    color: egui::Color32,
}

/// One frame of overlay content, built before the child viewport is drawn.
struct OverlayView {
    title: String,
    detail: Option<String>,
    dot: egui::Color32,
    /// True while dictation/pasting runs: show Cancel. False for a final
    /// message: show Close.
    cancel: bool,
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum OverlayAction {
    None,
    Cancel,
    Close,
}

/// Draw the overlay bar. Busy states offer Cancel; final messages stay on
/// screen with a Close button instead of vanishing after a timer.
fn overlay_ui(
    ui: &mut egui::Ui,
    title: &str,
    detail: Option<&str>,
    dot: egui::Color32,
    cancel: bool,
) -> OverlayAction {
    let mut action = OverlayAction::None;
    ui.with_layout(egui::Layout::left_to_right(egui::Align::Center), |ui| {
        let (rect, _) = ui.allocate_exact_size(egui::vec2(14.0, 20.0), egui::Sense::hover());
        ui.painter().circle_filled(rect.center(), 5.0, dot);
        ui.label(
            egui::RichText::new(title)
                .size(theme::FONT_BODY)
                .color(theme::TEXT_PRIMARY),
        );
        if let Some(detail) = detail {
            ui.add(
                egui::Label::new(
                    egui::RichText::new(detail)
                        .size(theme::FONT_FOOTER)
                        .color(theme::TEXT_MUTED),
                )
                .wrap(),
            );
        }
        ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
            let (label, color) = if cancel {
                ("Cancel", theme::DANGER_TEXT)
            } else {
                ("Close", theme::TEXT_PRIMARY)
            };
            let button = egui::Button::new(
                egui::RichText::new(label)
                    .size(theme::FONT_SMALL)
                    .color(color),
            )
            .fill(theme::BG_INPUT)
            .rounding(egui::Rounding::same(theme::RADIUS_INPUT))
            .min_size(egui::vec2(76.0, 30.0));
            if ui.add(button).clicked() {
                action = if cancel {
                    OverlayAction::Cancel
                } else {
                    OverlayAction::Close
                };
            }
        });
    });
    action
}

/// Wrapped paragraph text. Never truncates to a single line.
fn wrapped(ui: &mut egui::Ui, text: &str, color: egui::Color32, size: f32) {
    ui.add(egui::Label::new(egui::RichText::new(text).color(color).size(size)).wrap());
}

/// Full-width text field width inside the current container.
fn field_width(ui: &egui::Ui) -> f32 {
    ui.available_width().max(160.0)
}

/// Secondary button with the warm custom frame and a consistent height.
fn action_button<'a>(label: &'a str) -> egui::Button<'a> {
    egui::Button::new(
        egui::RichText::new(label)
            .size(theme::FONT_BUTTON)
            .color(theme::TEXT_PRIMARY),
    )
    .rounding(egui::Rounding::same(theme::RADIUS_BUTTON))
    .min_size(egui::vec2(0.0, theme::RECORD_BTN_H))
}

fn info_box(ui: &mut egui::Ui, text: &str) {
    theme::info_frame().show(ui, |ui| {
        ui.set_width(ui.available_width());
        wrapped(ui, text, theme::INFO_TEXT, theme::FONT_INFO);
    });
    ui.add_space(theme::SPACE_MD);
}

fn section_header(ui: &mut egui::Ui, title: &str) {
    ui.add_space(theme::SPACE_XS);
    ui.label(
        egui::RichText::new(title)
            .font(egui::FontId::new(theme::FONT_SECTION, theme::serif()))
            .color(theme::TEXT_PRIMARY),
    );
    ui.add(egui::Separator::default().spacing(theme::SPACE_SM));
    ui.add_space(theme::SPACE_XS);
}

pub struct App {
    ctx: egui::Context,
    config: Config,
    config_path: PathBuf,
    history_path: PathBuf,
    settings_readable: bool,
    transcription_key: String,
    cleanup_key: String,
    vocabulary_text: String,
    status: String,
    transcript: String,
    edit_source: String,
    context_text: String,
    /// Focused app/field captured when the current recording started;
    /// used for original-field paste and opt-in cleanup context.
    focus: Option<uia::FocusInfo>,
    /// Text selected in the target app at recording start (Edit Mode).
    edit_selection: Option<String>,
    raw_transcript: String,
    lifecycle: Lifecycle,
    session: Session,
    recorder: Option<Recorder>,
    watchdog: Watchdog,
    record_started: Option<Instant>,
    cancelled: Arc<AtomicBool>,
    worker_rx: Option<Receiver<WorkerMsg>>,
    insert_rx: Option<Receiver<Result<()>>>,
    /// Offline-model download running in the background, if any.
    local_asr_rx: Option<Receiver<Result<()>>>,
    hook: Option<HookHandle>,
    hook_sink: Sink,
    shortcuts_on: bool,
    tray: Option<Tray>,
    devices: Vec<String>,
    window_hidden: bool,
    quitting: bool,
    history: History,
    history_ok: bool,
    overlay_flash: Option<OverlayFlash>,
    /// Live dictation is on for the current recording.
    live: bool,
    live_chunker: Option<Chunker>,
    live_rate: u32,
    live_tx: Option<Sender<LiveChunk>>,
    live_rx: Option<Receiver<(u64, Result<(String, bool)>)>>,
    /// Last time a live chunk went to the provider, to cap the request rate.
    last_live_send: Instant,
    /// Bumped per live session so a late result cannot mix into a new one.
    live_generation: u64,
    /// Text waiting to be typed into the Result box, like the macOS
    /// typewriter letter. The full text is already pasted independently.
    type_queue: std::collections::VecDeque<char>,
    type_tick: Instant,
    /// Shortcut field waiting for the next key combination.
    capture: Option<Capture>,
    /// An API key is present in Windows Credential Manager (setup checklist).
    key_saved: bool,
    /// The floating Typewriter page window is open.
    typewriter_open: bool,
    /// The saved-letters window is open.
    letters_window_open: bool,
    /// Last hold-shortcut press time (for double-tap lock).
    last_hold_down: Option<std::time::Instant>,
    /// Last synced launch-at-login value.
    launch_at_login_synced: bool,
    /// Where the recording notch is currently parked (fixed for the run).
    overlay_pos: Option<egui::Pos2>,
    /// The mini typewriter widget is open.
    mini_typewriter_open: bool,
    /// 0 = splash, 1 = home (box of letters), 2 = letter.
    typewriter_screen: usize,
    typewriter_selected: Option<u64>,
    typewriter_splash_start: Option<Instant>,
    typewriter_splash_typed: usize,
    /// Chosen paper and ink for the Typewriter page.
    paper: usize,
    ink: usize,
    ribbon: usize,
    margin: usize,
    scale: usize,
    stamp: usize,
    flower: usize,
    lamp: bool,
    /// Last shaped galley for the Typewriter page. The page repaints at
    /// display rate while text types, but the full text only needs to be
    /// re-laid-out when it (or the wrap width, font or ink) changes.
    tw_galley: Option<TwGalley>,
    letters: letters::Letters,
    letters_path: std::path::PathBuf,
}

impl App {
    pub fn new(cc: &eframe::CreationContext<'_>) -> Self {
        let config_path = config::config_path().unwrap_or_else(|_| PathBuf::from("config.json"));
        let history_path = config::history_path().unwrap_or_else(|_| PathBuf::from("history.json"));
        let letters_path = config_path
            .parent()
            .map(|p| p.join("letters.json"))
            .unwrap_or_else(|| PathBuf::from("letters.json"));
        let (config, settings_readable, load_status) = match Config::load(&config_path) {
            Ok(c) => (c, true, String::new()),
            Err(e) => (
                Config::default(),
                false,
                format!("{e} Your settings file was preserved; fix it or reset to defaults below."),
            ),
        };
        let vocabulary_text = config.vocabulary.join(", ");
        let key_saved = security::load(&config.transcription_url)
            .map(|key| !key.is_empty())
            .unwrap_or(false);
        let (history, history_ok) = match History::load(&history_path) {
            Ok(h) => (h, true),
            Err(_) => (History::default(), false),
        };
        let tray_status = if load_status.is_empty() {
            "Ready.".to_string()
        } else {
            load_status.clone()
        };
        // Tray clicks and hotkeys wake the UI thread directly, so the app
        // can stay event-driven and does not need a polling repaint loop.
        let ctx = cc.egui_ctx.clone();
        let tray_waker: notype_windows::tray::Waker = Arc::new({
            let ctx = ctx.clone();
            move || ctx.request_repaint()
        });
        let (tray, tray_note) = match Tray::new(tray_waker) {
            Ok(t) => (Some(t), String::new()),
            Err(e) => (
                None,
                format!("Tray icon unavailable ({e}); the window will stay open."),
            ),
        };
        let mut app = Self {
            ctx,
            config,
            config_path,
            history_path,
            settings_readable,
            transcription_key: String::new(),
            cleanup_key: String::new(),
            vocabulary_text,
            status: if tray_note.is_empty() {
                tray_status
            } else {
                tray_note
            },
            transcript: String::new(),
            edit_source: String::new(),
            context_text: String::new(),
            focus: None,
            edit_selection: None,
            raw_transcript: String::new(),
            lifecycle: Lifecycle::default(),
            session: Session::default(),
            recorder: None,
            watchdog: Watchdog::default(),
            record_started: None,
            cancelled: Arc::new(AtomicBool::new(false)),
            worker_rx: None,
            insert_rx: None,
            local_asr_rx: None,
            hook: None,
            hook_sink: new_sink(),
            shortcuts_on: false,
            tray,
            devices: Vec::new(),
            window_hidden: false,
            quitting: false,
            history,
            history_ok,
            overlay_flash: None,
            live: false,
            live_chunker: None,
            live_rate: 0,
            live_tx: None,
            live_rx: None,
            last_live_send: Instant::now(),
            live_generation: 0,
            type_queue: std::collections::VecDeque::new(),
            type_tick: Instant::now(),
            capture: None,
            key_saved,
            typewriter_open: false,
            letters_window_open: false,
            last_hold_down: None,
            launch_at_login_synced: false,
            mini_typewriter_open: false,
            overlay_pos: None,
            typewriter_screen: 0,
            typewriter_selected: None,
            typewriter_splash_start: None,
            typewriter_splash_typed: 0,
            paper: 0,
            ink: 0,
            ribbon: 0,
            margin: 1,
            scale: 1,
            stamp: 0,
            flower: 0,
            lamp: false,
            tw_galley: None,
            letters: letters::Letters::load(&letters_path).unwrap_or_default(),
            letters_path: letters_path.clone(),
        };
        // Restore the persisted shortcut choice: dictation shortcuts are the
        // point of the app, so they switch back on at launch unless the user
        // turned them off and saved.
        let enabled = app.config.shortcuts_enabled;
        app.set_shortcuts(enabled);
        app
    }

    fn busy(&self) -> bool {
        self.lifecycle.phase != Phase::Idle
    }

    /// True while dictation or insertion needs the floating overlay. Live
    /// chunk work also counts so its result is picked up without a timer.
    fn overlay_busy(&self) -> bool {
        self.lifecycle.phase != Phase::Idle || self.insert_rx.is_some() || self.live_rx.is_some()
    }

    /// Queue text for the typewriter reveal in the Result box. `replace`
    /// starts a fresh result; otherwise the text is appended with a space.
    fn start_typing(&mut self, text: String, replace: bool) {
        if replace {
            self.transcript.clear();
            self.type_queue.clear();
        } else if !self.transcript.is_empty() && !self.transcript.ends_with(char::is_whitespace) {
            self.transcript.push(' ');
        }
        self.type_queue.extend(text.chars());
        self.type_tick = Instant::now();
    }

    /// Reveal queued text at about 33 characters per second (the macOS
    /// typewriter speed of 0.03 s per key). `type_tick` is the deadline of
    /// the next character, so the UI only repaints when a character is
    /// actually due instead of polling at display rate.
    fn pump_typing(&mut self) {
        if self.type_queue.is_empty() {
            return;
        }
        let now = Instant::now();
        let mut revealed = 0usize;
        while revealed < MAX_REVEAL_PER_FRAME {
            if now < self.type_tick {
                break;
            }
            let Some(character) = self.type_queue.pop_front() else {
                break;
            };
            self.transcript.push(character);
            if self.config.typing_sound {
                match character {
                    '\n' => typing_sound::bell(),
                    ' ' => {}
                    _ => typing_sound::key(),
                }
            }
            revealed += 1;
            self.type_tick += CHAR_INTERVAL;
        }
    }

    /// The Typewriter page: a paper window where the result text types out
    /// in the Special Elite face with a blinking guide, like the macOS
    /// typewriter letter. Paper and ink cycle; Copy and Clear act on the text.
    fn show_typewriter(&mut self, ctx: &egui::Context) {
        if !self.typewriter_open {
            return;
        }
        let papers = [
            ("Cream", egui::Color32::from_rgb(0xEC, 0xE7, 0xDC)),
            ("Ivory", egui::Color32::from_rgb(0xF5, 0xF2, 0xE8)),
            ("Grey", egui::Color32::from_rgb(0xDD, 0xDB, 0xD5)),
            ("Kraft", egui::Color32::from_rgb(0xC7, 0xA8, 0x80)),
            ("Airmail", egui::Color32::from_rgb(0xE0, 0xE8, 0xF0)),
        ];
        let inks = [
            ("Black", egui::Color32::from_rgb(0x1E, 0x1C, 0x1A)),
            ("Blue-black", egui::Color32::from_rgb(0x1C, 0x26, 0x42)),
            ("Brown", egui::Color32::from_rgb(0x4A, 0x2E, 0x20)),
            ("Red", egui::Color32::from_rgb(0x9C, 0x24, 0x1E)),
        ];
        let (paper_name, paper) = papers[self.paper % papers.len()];
        let (ink_name, ink) = inks[self.ink % inks.len()];
        let text = self.queued_transcript();
        let typing = !self.type_queue.is_empty();
        let monitor = ctx
            .input(|i| i.viewport().monitor_size)
            .unwrap_or(egui::vec2(1280.0, 800.0));
        let size = egui::vec2(760.0, 620.0);
        let position = egui::pos2(
            (monitor.x - size.x) / 2.0,
            ((monitor.y - size.y) / 2.0 - 30.0).max(0.0),
        );
        let builder = egui::ViewportBuilder::default()
            .with_title("Notype Typewriter")
            .with_inner_size(size)
            .with_min_inner_size([420.0, 320.0])
            .with_position(position)
            .with_resizable(true);
        let mut tw_galley = self.tw_galley.take();
        let action = ctx.show_viewport_immediate(
            egui::ViewportId::from_hash_of("notype_typewriter"),
            builder,
            |ctx, class| -> TypewriterAction {
                if class == egui::ViewportClass::Embedded {
                    return TypewriterAction::default();
                }
                let mut action = TypewriterAction::default();
                egui::CentralPanel::default()
                    .frame(
                        egui::Frame::none()
                            .fill(paper)
                            .inner_margin(egui::Margin::symmetric(26.0, 18.0)),
                    )
                    .show(ctx, |ui| {
                        ui.horizontal_wrapped(|ui| {
                            ui.label(
                                egui::RichText::new("Notype Typewriter")
                                    .font(egui::FontId::new(theme::FONT_BODY, theme::typewriter()))
                                    .color(ink.gamma_multiply(0.7)),
                            );
                            ui.with_layout(
                                egui::Layout::right_to_left(egui::Align::Center),
                                |ui| {
                                    if ui.add(action_button("Close")).clicked() {
                                        action.close = true;
                                    }
                                    if ui.add(action_button("Copy")).clicked() {
                                        action.copy = true;
                                    }
                                    if ui.add(action_button("Clear page")).clicked() {
                                        action.clear = true;
                                    }
                                    if ui.add(action_button(&format!("Ink: {ink_name}"))).clicked()
                                    {
                                        action.ink = true;
                                    }
                                    if ui
                                        .add(action_button(&format!("Paper: {paper_name}")))
                                        .clicked()
                                    {
                                        action.paper = true;
                                    }
                                    if ui
                                        .add(action_button(&format!(
                                            "Ribbon: {}",
                                            match self.ribbon % 3 {
                                                0 => "Clean",
                                                1 => "Faded",
                                                _ => "Worn",
                                            }
                                        )))
                                        .clicked()
                                    {
                                        action.ribbon = true;
                                    }
                                    if ui
                                        .add(action_button(&format!(
                                            "Margin: {}",
                                            match self.margin % 3 {
                                                0 => "Narrow",
                                                1 => "Printed",
                                                _ => "Wide",
                                            }
                                        )))
                                        .clicked()
                                    {
                                        action.margin = true;
                                    }
                                    if ui
                                        .add(action_button(&format!(
                                            "Size: {}",
                                            match self.scale % 3 {
                                                0 => "Small",
                                                1 => "Normal",
                                                _ => "Large",
                                            }
                                        )))
                                        .clicked()
                                    {
                                        action.scale = true;
                                    }
                                    if ui
                                        .add(action_button(&format!(
                                            "Stamp: {}",
                                            match self.stamp % 5 {
                                                0 => "None",
                                                1 => "Postmark",
                                                2 => "Seal",
                                                3 => "Stamp",
                                                _ => "Wax",
                                            }
                                        )))
                                        .clicked()
                                    {
                                        action.stamp = true;
                                    }
                                    if ui
                                        .add(action_button(&format!(
                                            "Flower: {}",
                                            match self.flower % 6 {
                                                0 => "None",
                                                1 => "Daisy",
                                                2 => "Rose",
                                                3 => "Tulip",
                                                4 => "Lily",
                                                _ => "Violet",
                                            }
                                        )))
                                        .clicked()
                                    {
                                        action.flower = true;
                                    }
                                    if ui
                                        .add(action_button(&format!(
                                            "Lamp: {}",
                                            if self.lamp { "on" } else { "off" }
                                        )))
                                        .clicked()
                                    {
                                        action.lamp = true;
                                    }
                                    if ui.add(action_button("Paste result")).clicked() {
                                        action.paste = true;
                                    }
                                    if ui.add(action_button("Export text")).clicked() {
                                        action.export = true;
                                    }
                                    if ui.add(action_button("Export PNG")).clicked() {
                                        action.export_png = true;
                                    }
                                    if ui.add(action_button("New letter")).clicked() {
                                        action.new_letter = true;
                                    }
                                    if ui.add(action_button("Letters")).clicked() {
                                        action.letters = true;
                                    }
                                },
                            );
                        });
                        ui.add_space(theme::SPACE_SM);
                        ui.separator();
                        ui.add_space(theme::SPACE_MD);
                        if self.lamp {
                            ui.painter().rect_filled(
                                ui.max_rect(),
                                0.0,
                                egui::Color32::from_rgba_unmultiplied(0, 0, 0, 150),
                            );
                        }
                        let font_size = match self.scale % 3 {
                            0 => 15.0,
                            1 => 19.0,
                            _ => 23.0,
                        };
                        let font = egui::FontId::new(font_size, theme::typewriter());
                        let margin_px = match self.margin % 3 {
                            0 => 24.0,
                            1 => 44.0,
                            _ => 70.0,
                        };
                        egui::ScrollArea::vertical()
                            .auto_shrink([false, false])
                            .show(ui, |ui| {
                                if text.is_empty() {
                                    ui.label(
                                        egui::RichText::new("Speak, and the words will type here.")
                                            .font(egui::FontId::new(16.0, theme::typewriter()))
                                            .color(ink.gamma_multiply(0.5)),
                                    );
                                    return;
                                }
                                let wrap = (ui.available_width() - margin_px * 2.0).max(120.0);
                                // Shape the whole page only when the text,
                                // wrap width, font or ink changed; the
                                // viewport repaints at display rate while
                                // typing, so re-laying out every frame is
                                // what made the Typewriter page lag.
                                let galley = match tw_galley.as_ref() {
                                    Some(cache)
                                        if cache.text == text
                                            && cache.wrap == wrap
                                            && cache.font == font
                                            && cache.color == ink =>
                                    {
                                        cache.galley.clone()
                                    }
                                    _ => {
                                        let galley = ui.painter().layout(
                                            text.clone(),
                                            font.clone(),
                                            ink,
                                            wrap,
                                        );
                                        tw_galley = Some(TwGalley {
                                            text: text.clone(),
                                            wrap,
                                            font: font.clone(),
                                            color: ink,
                                            galley: galley.clone(),
                                        });
                                        galley
                                    }
                                };
                                let padding = egui::vec2(6.0, 6.0);
                                let (rect, _) = ui.allocate_exact_size(
                                    galley.size() + padding * 2.0,
                                    egui::Sense::hover(),
                                );
                                let origin = rect.left_top() + egui::vec2(margin_px, 0.0) + padding;
                                ui.painter().galley(origin, galley.clone(), ink);
                                if typing {
                                    let time = ui.input(|i| i.time);
                                    if (time * 2.5) as i64 % 2 == 0 {
                                        let caret = egui::Rect::from_min_size(
                                            origin
                                                + galley.rect.max.to_vec2()
                                                + egui::vec2(2.0, -font_size),
                                            egui::vec2(9.0, font_size),
                                        );
                                        ui.painter().rect_filled(caret, 1.0, theme::HEADER_BG);
                                    }
                                }
                            });
                    });
                action
            },
        );
        self.tw_galley = tw_galley;
        if action.close {
            self.typewriter_open = false;
        }
        if action.paper {
            self.paper = (self.paper + 1) % 5;
            self.tw_galley = None;
        }
        if action.ink {
            self.ink = (self.ink + 1) % 4;
            self.tw_galley = None;
        }
        if action.ribbon {
            self.ribbon = (self.ribbon + 1) % 3;
        }
        if action.margin {
            self.margin = (self.margin + 1) % 3;
            self.tw_galley = None;
        }
        if action.scale {
            self.scale = (self.scale + 1) % 3;
            self.tw_galley = None;
        }
        if action.stamp {
            self.stamp = (self.stamp + 1) % 5;
        }
        if action.flower {
            self.flower = (self.flower + 1) % 6;
        }
        if action.lamp {
            self.lamp = !self.lamp;
        }
        if action.paste {
            if !self.transcript.is_empty() {
                if !text.is_empty() && !text.ends_with(char::is_whitespace) {
                    // append to the page via transcript? page shows transcript
                }
            }
        }
        if action.export {
            let path = self
                .letters_path
                .parent()
                .map(|p| p.join("typewriter-export.txt"))
                .unwrap_or_else(|| std::path::PathBuf::from("typewriter-export.txt"));
            let _ = config::atomic_save(&path, text.as_bytes());
            self.status = format!("Letter exported to {}.", path.display());
        }
        if action.export_png {
            // Create a simple PNG with the paper color background (1080x1920 for Stories).
            let paper_color = match self.paper % 5 {
                0 => (0xEC, 0xE7, 0xDC),
                1 => (0xF5, 0xF2, 0xE8),
                2 => (0xDD, 0xDB, 0xD5),
                3 => (0xC7, 0xA8, 0x80),
                _ => (0xE0, 0xE8, 0xF0),
            };
            let (w, h) = (1080u32, 1920u32);
            let mut buf = vec![0u8; (w * h * 4) as usize];
            for i in 0..(w * h) as usize {
                buf[i * 4] = paper_color.0;
                buf[i * 4 + 1] = paper_color.1;
                buf[i * 4 + 2] = paper_color.2;
                buf[i * 4 + 3] = 255;
            }
            let path = self
                .letters_path
                .parent()
                .map(|p| p.join("typewriter-export.png"))
                .unwrap_or_else(|| std::path::PathBuf::from("typewriter-export.png"));
            let file = std::fs::File::create(&path).ok();
            if let Some(file) = file {
                let mut encoder = png::Encoder::new(file, w, h);
                encoder.set_color(png::ColorType::Rgba);
                encoder.set_depth(png::BitDepth::Eight);
                if let Ok(mut writer) = encoder.write_header() {
                    let _ = writer.write_image_data(&buf);
                }
            }
            // Also save the text alongside
            let txt_path = self
                .letters_path
                .parent()
                .map(|p| p.join("typewriter-export.txt"))
                .unwrap_or_else(|| std::path::PathBuf::from("typewriter-export.txt"));
            let _ = config::atomic_save(&txt_path, text.as_bytes());
            self.status = format!("PNG exported to {}.", path.display());
        }
        if action.copy {
            self.status = match insertion::copy_text(&text) {
                Ok(()) => "Typewriter text copied.".into(),
                Err(e) => e.to_string(),
            };
        }
        if action.clear {
            self.transcript.clear();
            self.raw_transcript.clear();
            self.type_queue.clear();
            self.status = "Typewriter page cleared.".into();
        }
        if action.new_letter {
            let id = self.letters.new_letter(&text);
            let _ = self.letters.save(&self.letters_path);
            self.transcript.clear();
            self.raw_transcript.clear();
            self.type_queue.clear();
            self.status = format!("Letter saved (#{}).", id);
        }
        if action.letters {
            self.letters_window_open = !self.letters_window_open;
        }
    }

    /// The Result text including characters still waiting to be typed.
    fn queued_transcript(&self) -> String {
        let mut text = self.transcript.clone();
        text.extend(self.type_queue.iter());
        text
    }

    /// Turn the next key press (with modifiers) into shortcut text, like a
    /// shortcut recorder. Esc cancels without a change.
    fn capture_shortcut(&mut self, ctx: &egui::Context) {
        let Some(target) = self.capture else {
            return;
        };
        let mut pressed: Option<(bool, bool, bool, egui::Key)> = None;
        ctx.input(|input| {
            for event in &input.events {
                if let egui::Event::Key {
                    key,
                    pressed: true,
                    modifiers,
                    ..
                } = event
                {
                    pressed = Some((modifiers.ctrl, modifiers.alt, modifiers.shift, *key));
                }
            }
        });
        let Some((ctrl, alt, shift, key)) = pressed else {
            return;
        };
        if key == egui::Key::Escape && !ctrl && !alt && !shift {
            self.capture = None;
            self.status = "Shortcut capture cancelled.".into();
            return;
        }
        let Some(name) = shortcut_key_name(key) else {
            self.status = "That key cannot be used. Use a letter, digit, F-key or Space.".into();
            self.capture = None;
            return;
        };
        if !ctrl && !alt && !shift {
            self.status = "Hold Ctrl, Alt or Shift with the key.".into();
            return;
        }
        let mut text = String::new();
        if ctrl {
            text.push_str("CTRL+");
        }
        if alt {
            text.push_str("ALT+");
        }
        if shift {
            text.push_str("SHIFT+");
        }
        text.push_str(name);
        let restart = self.shortcuts_on;
        if restart {
            self.set_shortcuts(false);
        }
        match target {
            Capture::Hold => self.config.hold_shortcut = text.clone(),
            Capture::Toggle => self.config.toggle_shortcut = text.clone(),
        }
        self.capture = None;
        if restart {
            self.set_shortcuts(true);
        }
        self.status = format!("Shortcut set to {text}. Save settings to keep it.");
    }

    /// Write the saved history to a plain text file next to the settings.
    fn export_history(&mut self) {
        let path = match self.config_path.parent() {
            Some(dir) => dir.join("history-export.txt"),
            None => return,
        };
        let mut text = String::new();
        for entry in &self.history.entries {
            text.push_str(&format!(
                "{} (Unix seconds)\n{}\n\n",
                entry.timestamp, entry.text
            ));
        }
        match config::atomic_save(&path, text.as_bytes()) {
            Ok(()) => self.status = format!("History exported to {}.", path.display()),
            Err(e) => self.status = e.to_string(),
        }
    }

    fn flash_overlay(&mut self, text: &str, color: egui::Color32) {
        self.overlay_flash = Some(OverlayFlash {
            text: text.to_owned(),
            color,
        });
    }

    fn overlay_view(&self, time: f64) -> Option<OverlayView> {
        let dots = ".".repeat(1 + (time * 2.0) as usize % 3);
        match self.lifecycle.phase {
            Phase::Recording => {
                let secs = self
                    .record_started
                    .map(|t| t.elapsed().as_secs())
                    .unwrap_or(0);
                let pulse = 0.45 + 0.55 * ((time * 3.0).sin() * 0.5 + 0.5) as f32;
                Some(OverlayView {
                    title: if self.live {
                        format!("Listening live  {}:{:02}", secs / 60, secs % 60)
                    } else {
                        format!("Recording  {}:{:02}", secs / 60, secs % 60)
                    },
                    detail: Some(if self.live {
                        format!(
                            "Text pastes at pauses · {} stops",
                            self.config.toggle_shortcut
                        )
                    } else {
                        format!("{} to toggle · Esc cancels", self.config.toggle_shortcut)
                    }),
                    dot: theme::DANGER_TEXT.gamma_multiply(pulse),
                    cancel: true,
                })
            }
            Phase::Transcribing | Phase::Processing => {
                let text = if self.insert_rx.is_some() {
                    "Pasting into the focused app"
                } else {
                    "Transcribing and cleaning up"
                };
                Some(OverlayView {
                    title: format!("{text}{dots}"),
                    detail: None,
                    dot: theme::ACCENT_HOVER,
                    cancel: true,
                })
            }
            Phase::Idle => {
                if self.insert_rx.is_some() {
                    return Some(OverlayView {
                        title: format!("Pasting into the focused app{dots}"),
                        detail: None,
                        dot: theme::ACCENT_HOVER,
                        cancel: true,
                    });
                }
                self.overlay_flash.as_ref().map(|flash| OverlayView {
                    title: flash.text.clone(),
                    detail: None,
                    dot: flash.color,
                    cancel: false,
                })
            }
        }
    }

    /// Draw the always-on-top recording bar at the top center of the screen.
    /// It stays open after text is pasted; the user closes it with Close.
    fn show_letters_window(&mut self, ctx: &egui::Context) {
        if !self.letters_window_open {
            return;
        }
        let size = egui::vec2(420.0, 520.0);
        let monitor = ctx
            .input(|i| i.viewport().monitor_size)
            .unwrap_or(egui::vec2(1280.0, 800.0));
        let pos = egui::pos2(monitor.x - size.x - 40.0, 80.0);
        let builder = egui::ViewportBuilder::default()
            .with_title("Box of letters")
            .with_inner_size(size)
            .with_min_inner_size([320.0, 240.0])
            .with_position(pos)
            .with_resizable(true);
        let mut open_id: Option<u64> = None;
        let mut delete_id: Option<u64> = None;
        let close_flag = std::sync::Arc::new(std::sync::atomic::AtomicBool::new(false));
        let close_flag_ui = close_flag.clone();
        ctx.show_viewport_immediate(
            egui::ViewportId::from_hash_of("notype_letters"),
            builder,
            |ctx, class| {
                if class == egui::ViewportClass::Embedded {
                    return;
                }
                egui::CentralPanel::default()
                    .frame(
                        egui::Frame::none()
                            .fill(egui::Color32::from_rgb(0xEC, 0xE7, 0xDC))
                            .inner_margin(egui::Margin::symmetric(16.0, 14.0)),
                    )
                    .show(ctx, |ui| {
                        ui.horizontal(|ui| {
                            ui.label(
                                egui::RichText::new("Box of letters")
                                    .font(egui::FontId::new(18.0, theme::typewriter()))
                                    .color(egui::Color32::from_rgb(0x1E, 0x1C, 0x1A)),
                            );
                            ui.with_layout(
                                egui::Layout::right_to_left(egui::Align::Center),
                                |ui| {
                                    if ui.add(action_button("Close")).clicked() {
                                        close_flag_ui.store(true, std::sync::atomic::Ordering::Relaxed);
                                    }
                                },
                            );
                        });
                        ui.add_space(8.0);
                        ui.separator();
                        ui.add_space(8.0);
                        if self.letters.items.is_empty() {
                            ui.label(
                                egui::RichText::new("No saved letters yet. Use New letter on the Typewriter page.")
                                    .font(egui::FontId::new(14.0, theme::typewriter()))
                                    .color(egui::Color32::from_rgb(0x1E, 0x1C, 0x1A).gamma_multiply(0.6)),
                            );
                            return;
                        }
                        egui::ScrollArea::vertical().show(ui, |ui| {
                            for letter in &self.letters.items {
                                ui.horizontal(|ui| {
                                    ui.label(
                                        egui::RichText::new(&letter.title)
                                            .font(egui::FontId::new(14.0, theme::typewriter()))
                                            .color(egui::Color32::from_rgb(0x1E, 0x1C, 0x1A)),
                                    );
                                    ui.with_layout(
                                        egui::Layout::right_to_left(egui::Align::Center),
                                        |ui| {
                                            if ui.add(action_button("Delete")).clicked() {
                                                delete_id = Some(letter.id);
                                            }
                                            if ui.add(action_button("Open")).clicked() {
                                                open_id = Some(letter.id);
                                            }
                                        },
                                    );
                                });
                                ui.add_space(4.0);
                            }
                        });
                    });
            },
        );
        if let Some(id) = open_id {
            if let Some(letter) = self.letters.get(id) {
                self.transcript = letter.text.clone();
                self.raw_transcript = letter.text.clone();
                self.type_queue.clear();
                self.paper = letter.style.paper;
                self.ink = letter.style.ink;
                self.ribbon = letter.style.ribbon;
                self.margin = letter.style.margin;
                self.scale = letter.style.scale;
                self.stamp = letter.style.stamp;
                self.flower = letter.style.flower;
                self.lamp = letter.style.lamp;
                self.tw_galley = None;
                self.status = "Letter opened.".into();
            }
        }
        if let Some(id) = delete_id {
            self.letters.delete(id);
            let _ = self.letters.save(&self.letters_path);
            self.status = "Letter deleted.".into();
        }
        if close_flag.load(std::sync::atomic::Ordering::Relaxed) {
            self.letters_window_open = false;
        }
    }
    fn show_mini_typewriter(&mut self, ctx: &egui::Context) {
        if !self.mini_typewriter_open {
            return;
        }
        let text = self.queued_transcript();
        let typing = !self.type_queue.is_empty();
        let monitor = ctx
            .input(|i| i.viewport().monitor_size)
            .unwrap_or(egui::vec2(1280.0, 800.0));
        let size = egui::vec2(360.0, 150.0);
        let pos = egui::pos2(monitor.x - size.x - 24.0, monitor.y - size.y - 24.0);
        let close_flag = std::sync::Arc::new(std::sync::atomic::AtomicBool::new(false));
        let close_flag_ui = close_flag.clone();
        let builder = egui::ViewportBuilder::default()
            .with_title("Notype Mini Typewriter")
            .with_inner_size(size)
            .with_min_inner_size(size)
            .with_max_inner_size(size)
            .with_position(pos)
            .with_decorations(false)
            .with_always_on_top()
            .with_resizable(false);
        ctx.show_viewport_immediate(
            egui::ViewportId::from_hash_of("notype_mini"),
            builder,
            |ctx, class| {
                if class == egui::ViewportClass::Embedded {
                    return;
                }
                egui::CentralPanel::default()
                    .frame(
                        egui::Frame::none()
                            .fill(egui::Color32::from_rgb(0xEC, 0xE7, 0xDC))
                            .inner_margin(egui::Margin::symmetric(14.0, 10.0)),
                    )
                    .show(ctx, |ui| {
                        ui.horizontal(|ui| {
                            ui.label(
                                egui::RichText::new("notype")
                                    .font(egui::FontId::new(12.0, theme::typewriter()))
                                    .color(
                                        egui::Color32::from_rgb(0x1E, 0x1C, 0x1A)
                                            .gamma_multiply(0.6),
                                    ),
                            );
                            ui.with_layout(
                                egui::Layout::right_to_left(egui::Align::Center),
                                |ui| {
                                    if ui
                                        .add(
                                            egui::Button::new("x").fill(egui::Color32::TRANSPARENT),
                                        )
                                        .clicked()
                                    {
                                        close_flag_ui
                                            .store(true, std::sync::atomic::Ordering::Relaxed);
                                        ctx.send_viewport_cmd(egui::ViewportCommand::Close);
                                    }
                                },
                            );
                        });
                        let font = egui::FontId::new(15.0, theme::typewriter());
                        let color = egui::Color32::from_rgb(0x1E, 0x1C, 0x1A);
                        let wrap = ui.available_width().max(60.0);
                        let galley =
                            ui.fonts(|f| f.layout(text.clone(), font.clone(), color, wrap));
                        let (rect, _) = ui.allocate_exact_size(
                            egui::vec2(ui.available_width(), galley.size().y.max(18.0)),
                            egui::Sense::hover(),
                        );
                        let origin = rect.left_top();
                        ui.painter().galley(origin, galley.clone(), color);
                        if typing {
                            let time = ui.input(|i| i.time);
                            if (time * 2.5) as i64 % 2 == 0 {
                                let caret = egui::Rect::from_min_size(
                                    origin + galley.rect.max.to_vec2() + egui::vec2(2.0, -15.0),
                                    egui::vec2(8.0, 15.0),
                                );
                                ui.painter().rect_filled(
                                    caret,
                                    1.0,
                                    egui::Color32::from_rgb(0x03, 0x4F, 0x46),
                                );
                            }
                        }
                    });
            },
        );
        if close_flag.load(std::sync::atomic::Ordering::Relaxed) {
            self.mini_typewriter_open = false;
        }
    }

    fn show_overlay(&mut self, ctx: &egui::Context) {
        if !self.config.recording_popup {
            self.overlay_pos = None;
            return;
        }
        let time = ctx.input(|i| i.time);
        let Some(view) = self.overlay_view(time) else {
            self.overlay_pos = None;
            return;
        };
        // Park the notch once, on the monitor that holds the mouse cursor,
        // and keep it there for the whole run instead of following the mouse.
        if self.overlay_pos.is_none() {
            #[cfg(windows)]
            fn cursor_x() -> Option<f32> {
                #[repr(C)]
                struct Point {
                    x: i32,
                    y: i32,
                }
                #[link(name = "user32")]
                extern "system" {
                    fn GetCursorPos(point: *mut Point) -> i32;
                }
                let mut point = Point { x: 0, y: 0 };
                if unsafe { GetCursorPos(&mut point) } != 0 {
                    Some(point.x as f32)
                } else {
                    None
                }
            }
            #[cfg(not(windows))]
            fn cursor_x() -> Option<f32> {
                None
            }
            let monitor = ctx
                .input(|i| i.viewport().monitor_size)
                .unwrap_or(egui::vec2(1920.0, 1080.0));
            let center_x = cursor_x().unwrap_or(monitor.x * 0.5);
            self.overlay_pos = Some(egui::pos2(
                (center_x - OVERLAY_W * 0.5).max(0.0),
                OVERLAY_TOP,
            ));
        }
        let pos = self.overlay_pos.unwrap_or(egui::pos2(0.0, OVERLAY_TOP));
        let builder = egui::ViewportBuilder::default()
            .with_title("Notype recording overlay")
            .with_inner_size([OVERLAY_W, OVERLAY_H])
            .with_min_inner_size([OVERLAY_W, OVERLAY_H])
            .with_max_inner_size([OVERLAY_W, OVERLAY_H])
            .with_position(pos)
            .with_decorations(false)
            .with_resizable(false)
            .with_always_on_top()
            .with_active(false)
            .with_taskbar(false);
        // Move an already-open notch to the new spot.
        ctx.send_viewport_cmd_to(
            egui::ViewportId::from_hash_of("notype_overlay"),
            egui::ViewportCommand::OuterPosition(pos),
        );
        // Remembers where the user dragged the notch to.
        let drag_pos = std::sync::Arc::new(std::sync::Mutex::new(None::<egui::Pos2>));
        let drag_pos_ui = drag_pos.clone();
        let action = ctx.show_viewport_immediate(
            egui::ViewportId::from_hash_of("notype_overlay"),
            builder,
            |ctx, class| -> OverlayAction {
                if class == egui::ViewportClass::Embedded {
                    return OverlayAction::None;
                }
                let result = egui::CentralPanel::default()
                    .frame(
                        egui::Frame::none()
                            .fill(theme::BG_PANEL)
                            .stroke(egui::Stroke::new(theme::BORDER_WIDTH, theme::BORDER_CARD))
                            .inner_margin(egui::Margin::symmetric(
                                theme::SPACE_XL,
                                theme::SPACE_MD,
                            )),
                    )
                    .show(ctx, |ui| {
                        // Drag handle: a thin strip at the top. Dragging it
                        // moves the whole notch.
                        let drag = ui.allocate_response(
                            egui::vec2(ui.available_width(), 6.0),
                            egui::Sense::drag(),
                        );
                        if drag.dragged() {
                            ctx.send_viewport_cmd(egui::ViewportCommand::StartDrag);
                        }
                        let action = overlay_ui(
                            ui,
                            &view.title,
                            view.detail.as_deref(),
                            view.dot,
                            view.cancel,
                        );
                        // Remember where the window actually is.
                        if let Ok(mut slot) = drag_pos_ui.lock() {
                            if let Some(pos) = ctx.input(|i| i.viewport().outer_rect.map(|r| r.min))
                            {
                                *slot = Some(pos);
                            }
                        }
                        action
                    })
                    .inner;
                result
            },
        );
        // Persist the dragged position so the notch stays where the user put it.
        if let Ok(slot) = drag_pos.lock() {
            if let Some(pos) = *slot {
                self.overlay_pos = Some(pos);
            }
        }
        match action {
            OverlayAction::Cancel => self.cancel(),
            OverlayAction::Close => self.overlay_flash = None,
            OverlayAction::None => {}
        }
    }

    fn set_tray_status(&self, text: &str) {
        if self.config.recording_popup {
            if let Some(tray) = &self.tray {
                tray.set_status(&format!("Notype — {text}"));
            }
        }
    }

    fn start_recording(&mut self, manual: bool) {
        if self.lifecycle.start().is_none() {
            return;
        }
        self.overlay_flash = None;
        self.type_queue.clear();
        // Only a window/tray start marks the session as toggled. A shortcut
        // start must keep the reducer's state so that releasing the hold keys
        // (HoldUp) or pressing toggle again can stop this recording.
        if manual {
            self.session.begin_manual();
        }
        self.cancelled = Arc::new(AtomicBool::new(false));
        // Snapshot the focused app/field now — the target still has focus.
        // Used for original-field paste and opt-in cleanup context. Skip
        // when Notype itself is focused (button-initiated recordings).
        self.focus = if insertion::foreground_is_own_process() {
            self.edit_selection = None;
            None
        } else {
            self.edit_selection = uia::selected_text();
            uia::focused()
        };
        // Live dictation: cut the audio at pauses while you speak, so one
        // toggle starts it and the text arrives without a second press.
        // Edit Mode needs one whole instruction, so it never runs live.
        // Offline fallback works on a whole recording, so live chunking is
        // turned off when it is enabled: record first, then transcribe.
        let live = self.config.live_dictation
            && self.edit_source.trim().is_empty()
            && !self.config.local_fallback;
        diag::event(&format!(
            "start_recording manual={manual} live={live} phase={:?}",
            self.lifecycle.phase
        ));
        match Recorder::start(&self.config.microphone, self.config.keep_bluetooth_mic_ready) {
            Ok(recorder) => {
                self.live = live;
                self.live_chunker = None;
                self.live_tx = None;
                if live {
                    self.live_rate = recorder.rate();
                    self.live_chunker = Some(Chunker::new(self.live_rate));
                    self.live_generation += 1;
                    self.last_live_send = Instant::now() - Duration::from_secs(5);
                    self.transcript.clear();
                    self.raw_transcript.clear();
                    let (chunk_tx, chunk_rx) = channel();
                    let (result_tx, result_rx) = channel();
                    self.live_tx = Some(chunk_tx);
                    self.live_rx = Some(result_rx);
                    spawn_live_worker(
                        chunk_rx,
                        result_tx,
                        self.config.clone(),
                        self.cancelled.clone(),
                        self.ctx.clone(),
                    );
                }
                self.recorder = Some(recorder);
                diag::event(&format!(
                    "recording started rate={} live={live}",
                    self.recorder.as_ref().map(|r| r.rate()).unwrap_or(0)
                ));
                self.watchdog = Watchdog::default();
                self.record_started = Some(Instant::now());
                self.status = if live {
                    "Live dictation: speak now. Text pastes at each pause. Toggle again to stop."
                        .into()
                } else {
                    "Recording… speak now (120 s max), then stop.".into()
                };
                self.set_tray_status("recording");
            }
            Err(e) => {
                diag::event(&format!("Recorder::start failed: {e}"));
                self.lifecycle.cancel();
                self.session.reset();
                self.status = e.to_string();
                self.flash_overlay("Microphone error — check the window.", theme::DANGER_TEXT);
            }
        }
    }

    fn stop_recording(&mut self) {
        if self.live {
            self.stop_live();
            return;
        }
        let Some(generation) = self.lifecycle.stop() else {
            return;
        };
        self.session.reset();
        self.set_tray_status("transcribing");
        let Some(recorder) = self.recorder.take() else {
            self.lifecycle.cancel();
            return;
        };
        let audio = match recorder.stop() {
            Ok(bytes) => bytes,
            Err(e) => {
                self.lifecycle.cancel();
                self.status = e.to_string();
                return;
            }
        };
        let config = self.config.clone();
        let selected = if !self.edit_source.trim().is_empty() {
            Some(self.edit_source.clone())
        } else if self.config.edit_selection {
            self.edit_selection.clone()
        } else {
            None
        };
        let mut context = self.context_text.clone();
        if self.config.context_aware {
            if let Some(info) = &self.focus {
                let desc = uia::describe(info);
                if !desc.is_empty() {
                    if !context.is_empty() {
                        context.push('\n');
                    }
                    context.push_str(&desc);
                }
            }
        }
        let cancelled = self.cancelled.clone();
        let (tx, rx): (Sender<WorkerMsg>, Receiver<WorkerMsg>) = channel();
        self.worker_rx = Some(rx);
        self.status = "Transcribing and cleaning up…".into();
        let wake = self.ctx.clone();
        std::thread::spawn(move || {
            let result = (|| {
                let tkey = security::load(&config.transcription_url)?;
                let ckey = if config.cleanup_url == config.transcription_url {
                    tkey.clone()
                } else {
                    security::load(&config.cleanup_url)?
                };
                let provider = HttpProvider::new(config.clone(), tkey, ckey)?;
                let provider = FallbackProvider::new(provider, config.clone());
                pipeline::run_cancellable(
                    &provider,
                    &config,
                    audio,
                    selected.as_deref(),
                    &context,
                    || {},
                    &cancelled,
                )
            })();
            let _ = tx.send(WorkerMsg::Done { generation, result });
            wake.request_repaint();
        });
    }

    fn cancel(&mut self) {
        let was_busy = self.overlay_busy();
        alert_beep(self.config.alert_sounds);
        self.lifecycle.cancel();
        self.session.reset();
        self.cancelled.store(true, Ordering::Release);
        self.live = false;
        self.live_generation += 1;
        self.live_chunker = None;
        self.live_tx = None;
        self.live_rx = None;
        self.type_queue.clear();
        self.recorder = None;
        self.status = "Cancelled.".into();
        self.set_tray_status("ready");
        if was_busy {
            self.flash_overlay("Cancelled.", theme::TEXT_MUTED);
        }
    }

    fn toggle_dictation(&mut self) {
        match self.lifecycle.phase {
            Phase::Idle => self.start_recording(true),
            Phase::Recording => self.stop_recording(),
            _ => {}
        }
    }

    fn save_settings(&mut self) {
        if !self.settings_readable {
            self.status =
                "Settings file is unreadable; reset to defaults or fix the file first.".into();
            return;
        }
        self.config.vocabulary = config::vocabulary(&self.vocabulary_text);
        self.config.setup_complete = true;
        if let Err(e) = self.config.validate() {
            self.status = e.to_string();
            return;
        }
        if let Err(e) = credentials::save(
            &DesktopStore,
            &self.config,
            &self.transcription_key.clone(),
            &self.cleanup_key.clone(),
        ) {
            self.status = e.to_string();
            return;
        }
        match self.config.save(&self.config_path) {
            Ok(()) => {
                self.key_saved = !self.transcription_key.is_empty()
                    || security::load(&self.config.transcription_url)
                        .map(|key| !key.is_empty())
                        .unwrap_or(false);
                self.transcription_key.clear();
                self.cleanup_key.clear();
                self.status =
                    "Settings saved. API keys are stored in Windows Credential Manager.".into();
            }
            Err(e) => self.status = e.to_string(),
        }
    }

    fn delete_keys(&mut self) {
        match credentials::delete(&DesktopStore, &self.config) {
            Ok(()) => {
                self.key_saved = false;
                self.transcription_key.clear();
                self.cleanup_key.clear();
                self.status = "Saved API keys deleted from Windows Credential Manager.".into();
            }
            Err(e) => self.status = e.to_string(),
        }
    }

    fn apply_shortcut_event(&mut self, event: ShortcutEvent) {
        diag::event(&format!("shortcut event: {event:?}"));
        // Double-tap Hold to Talk: a second press within 400 ms locks the
        // recording (it keeps going after you release the key).
        if self.config.double_tap_to_toggle && event == ShortcutEvent::HoldDown {
            let now = std::time::Instant::now();
            let double = self
                .last_hold_down
                .map(|t| now.duration_since(t).as_millis() < 400)
                .unwrap_or(false);
            self.last_hold_down = Some(now);
            if double && self.lifecycle.phase == Phase::Idle {
                self.session.begin_manual();
                self.start_recording(false);
                return;
            }
            if double && self.lifecycle.phase == Phase::Recording {
                self.stop_recording();
                return;
            }
        }
        if event == ShortcutEvent::Cancel {
            if self.overlay_busy() {
                self.cancel();
            }
            return;
        }
        // Only the working phases count as busy for the reducer: a running
        // recording must accept Stop from the toggle shortcut and HoldUp.
        let busy = self.busy() && self.lifecycle.phase != Phase::Recording;
        match self.session.event(event, busy) {
            Some(ShortcutAction::Start) => {
                diag::event("shortcut: start dictation");
                self.start_recording(false)
            }
            Some(ShortcutAction::Stop) => {
                diag::event("shortcut: stop dictation");
                self.stop_recording()
            }
            None => {}
        }
    }

    fn set_shortcuts(&mut self, on: bool) {
        if on == self.shortcuts_on {
            return;
        }
        // Remember the choice so the next launch restores it; the hook
        // state itself is per-session.
        self.config.shortcuts_enabled = on;
        let _ = self.config.save(&self.config_path);
        if on {
            diag::event(&format!(
                "enabling shortcuts: hold={} toggle={}",
                self.config.hold_shortcut, self.config.toggle_shortcut
            ));
            let parsed = (|| -> Result<(hotkey::Combo, hotkey::Combo)> {
                Ok((
                    hotkey::parse(&self.config.hold_shortcut)?,
                    hotkey::parse(&self.config.toggle_shortcut)?,
                ))
            })();
            match parsed {
                Ok((hold, toggle)) => {
                    let sink = new_sink();
                    let waker: notype_windows::kbdhook::Waker = Arc::new({
                        let ctx = self.ctx.clone();
                        move || ctx.request_repaint()
                    });
                    match HookHandle::start(hold, toggle, sink.clone(), waker) {
                        Ok(handle) => {
                            diag::event("keyboard hook installed");
                            self.hook = Some(handle);
                            self.hook_sink = sink;
                            self.shortcuts_on = true;
                            self.status = format!(
                                "Shortcuts on: hold {} to talk, {} to toggle.",
                                self.config.hold_shortcut, self.config.toggle_shortcut
                            );
                        }
                        Err(e) => {
                            diag::event(&format!("keyboard hook failed: {e}"));
                            self.shortcuts_on = false;
                            self.status = e.to_string();
                        }
                    }
                }
                Err(e) => {
                    diag::event(&format!("shortcut parse failed: {e}"));
                    self.shortcuts_on = false;
                    self.status = e.to_string();
                }
            }
        } else {
            if let Some(handle) = self.hook.take() {
                handle.stop();
            }
            self.shortcuts_on = false;
            self.session.reset();
            self.status = "Global shortcuts off. Use Record / Stop in this window.".into();
        }
    }

    fn show_window(&mut self, ctx: &egui::Context) {
        ctx.send_viewport_cmd(egui::ViewportCommand::Visible(true));
        ctx.send_viewport_cmd(egui::ViewportCommand::Focus);
        self.window_hidden = false;
    }

    /// Spawn the paste worker. With `original` set and a focus snapshot
    /// from recording start, the worker first re-activates that window;
    /// if it is gone the paste is skipped rather than landing in whatever
    /// field has focus now.
    fn spawn_insert(&mut self, text: String, original: bool) {
        let (tx, rx): (Sender<Result<()>>, Receiver<Result<()>>) = channel();
        self.insert_rx = Some(rx);
        let focus = if original { self.focus.clone() } else { None };
        let preserve = self.config.preserve_clipboard;
        let wake = self.ctx.clone();
        std::thread::spawn(move || {
            let result = match &focus {
                Some(info) if !uia::activate_original(info) => Err(Error::Invalid(
                    "The original field is no longer available — paste skipped.",
                )),
                _ => insertion::paste_preserve(&text, preserve),
            };
            let _ = tx.send(result);
            wake.request_repaint();
        });
    }

    fn paste_result(&mut self) {
        if self.transcript.is_empty() {
            self.status = "No result to paste yet.".into();
        } else if !self.window_hidden {
            self.status = "Hide this window first (close it — it stays in the tray), focus your target field, then paste.".into();
        } else {
            let text = self.transcript.clone();
            self.status = "Pasting…".into();
            self.spawn_insert(text, self.config.insert_original_field);
        }
    }

    /// True while a live recording may still produce text.
    fn live_running(&self) -> bool {
        self.lifecycle.phase == Phase::Recording && self.live && self.recorder.is_some()
    }

    /// Stop live dictation: flush the last words, release the microphone and
    /// show a result message that stays until Close. The next toggle starts
    /// a new live session; no second press produces the text.
    fn stop_live(&mut self) {
        self.live = false;
        self.live_generation += 1;
        self.lifecycle.cancel();
        self.session.reset();
        let mut samples = Vec::new();
        if let (Some(chunker), Some(recorder)) = (&mut self.live_chunker, &self.recorder) {
            chunker.push(&recorder.take_samples());
            samples = chunker.take_all();
        }
        self.live_chunker = None;
        if let Some(recorder) = self.recorder.take() {
            let _ = recorder.stop();
        }
        self.record_started = None;
        self.status = "Live dictation stopped.".into();
        self.set_tray_status("ready");
        self.flash_overlay("Live dictation stopped.", theme::TEXT_MUTED);
        if !samples.is_empty() {
            self.send_live_chunk(samples);
        }
        // Close the worker after the chunks already queued.
        self.live_tx = None;
    }

    /// Queue one live chunk for the background worker. The worker keeps the
    /// provider client and runs one chunk at a time, so pastes stay in order.
    fn send_live_chunk(&mut self, samples: Vec<i16>) {
        if samples.is_empty() {
            return;
        }
        let Some(tx) = &self.live_tx else {
            return;
        };
        let audio = match wav(&samples, self.live_rate) {
            Ok(audio) => audio,
            // Silent or very short chunk: nothing to send or paste.
            Err(e) => {
                diag::event(&format!(
                    "live chunk dropped: {} samples, wav: {e}",
                    samples.len()
                ));
                return;
            }
        };
        diag::event(&format!("live chunk queued: {} wav bytes", audio.len()));
        let transcript = self.queued_transcript();
        let join_space = !transcript.is_empty() && !transcript.ends_with(char::is_whitespace);
        let paste = self.config.automatic_insertion
            && (self.window_hidden || !insertion::foreground_is_own_process());
        let _ = tx.send(LiveChunk {
            generation: self.live_generation,
            audio,
            join_space,
            paste,
        });
        self.last_live_send = Instant::now();
    }

    /// Apply one live chunk result. The text also collects in the result
    /// box, so nothing is lost when the paste target is Notype itself.
    fn handle_live_msg(&mut self, generation: u64, msg: Result<(String, bool)>) {
        if generation != self.live_generation {
            // Late result from an earlier live session: keep it out.
            return;
        }
        match msg {
            Ok((text, pasted)) => {
                diag::event(&format!(
                    "live result: {} chars pasted={pasted}",
                    text.len()
                ));
                if !text.is_empty() {
                    self.start_typing(text.clone(), false);
                    self.raw_transcript = self.queued_transcript();
                    if self.config.save_history && self.history_ok {
                        if self.history.append(&text).is_ok() {
                            let _ = self.history.save(&self.history_path);
                        }
                    }
                    self.status = if pasted {
                        "Live: text pasted into the focused app.".into()
                    } else {
                        "Live: text is ready in the result box.".into()
                    };
                }
            }
            Err(Error::Cancelled) => {}
            Err(Error::Http(429)) => {
                diag::event("live chunk failed: HTTP 429 rate limit");
                self.status =
                    "Provider rate limit hit. Live chunks slow down for a few seconds.".into();
            }
            Err(e) => {
                diag::event(&format!("live chunk failed: {e}"));
                self.status = format!("Live chunk failed: {e}")
            }
        }
    }

    fn quit(&mut self, ctx: &egui::Context) {
        self.quitting = true;
        if let Some(handle) = self.hook.take() {
            handle.stop();
        }
        self.shortcuts_on = false;
        ctx.send_viewport_cmd(egui::ViewportCommand::Close);
    }

    fn poll_events(&mut self, ctx: &egui::Context) {
        if let Some(tray) = &self.tray {
            for action in tray.poll() {
                match action {
                    TrayAction::Open => self.show_window(ctx),
                    TrayAction::Typewriter => {
                        self.typewriter_open = true;
                        self.status = "Typewriter opened.".into();
                    }
                    TrayAction::MiniTypewriter => {
                        self.mini_typewriter_open = !self.mini_typewriter_open;
                        self.status = if self.mini_typewriter_open {
                            "Mini typewriter shown.".into()
                        } else {
                            "Mini typewriter hidden.".into()
                        };
                    }
                    TrayAction::Toggle => self.toggle_dictation(),
                    TrayAction::Cancel => self.cancel(),
                    TrayAction::Quit => self.quit(ctx),
                }
            }
        }
        let events: Vec<ShortcutEvent> = {
            match self.hook_sink.lock() {
                Ok(mut q) => q.drain(..).collect(),
                Err(_) => Vec::new(),
            }
        };
        for event in events {
            self.apply_shortcut_event(event);
        }
        if self.lifecycle.phase == Phase::Recording {
            let (failed, full, frames) = match &self.recorder {
                Some(r) => (r.failed(), r.full(), r.frames()),
                None => (true, false, 0),
            };
            let elapsed = self.record_started.map(|t| t.elapsed()).unwrap_or_default();
            if failed {
                diag::event("microphone stream reported failure");
                self.recorder = None;
                self.lifecycle.cancel();
                self.session.reset();
                self.status = Error::Audio.to_string();
                self.flash_overlay("Microphone error — check the window.", theme::DANGER_TEXT);
            } else if full {
                self.status = "Recording limit reached; finishing…".into();
                self.stop_recording();
            } else if self.watchdog.stalled(elapsed, frames) && elapsed > Duration::from_secs(3) {
                diag::event(&format!(
                    "microphone stalled: {frames} frames in {:?}",
                    elapsed
                ));
                self.recorder = None;
                self.lifecycle.cancel();
                self.session.reset();
                self.status = format!("{}. The microphone stopped delivering audio.", Error::Audio);
                self.flash_overlay("Microphone stopped — check the window.", theme::DANGER_TEXT);
            }
        }
        // Live dictation: drain the microphone every frame, but send at most
        // one chunk per 1.2 s so the provider is not hit too fast.
        if self.live_running() {
            let due = self.last_live_send.elapsed() >= Duration::from_millis(1200);
            let chunk = match (&mut self.live_chunker, &self.recorder) {
                (Some(chunker), Some(recorder)) => {
                    chunker.push(&recorder.take_samples());
                    if due {
                        chunker.take_chunk()
                    } else {
                        None
                    }
                }
                _ => None,
            };
            if let Some(samples) = chunk {
                self.send_live_chunk(samples);
            }
        }
        let live_msg = match &self.live_rx {
            Some(rx) => match rx.try_recv() {
                Ok(msg) => Some(Some(msg)),
                Err(std::sync::mpsc::TryRecvError::Empty) => None,
                // The worker finished all queued chunks and stopped.
                Err(std::sync::mpsc::TryRecvError::Disconnected) => Some(None),
            },
            None => None,
        };
        match live_msg {
            Some(Some((generation, msg))) => {
                self.handle_live_msg(generation, msg);
            }
            Some(None) => self.live_rx = None,
            None => {}
        }
        if let Some(rx) = &self.worker_rx {
            if let Ok(msg) = rx.try_recv() {
                match msg {
                    WorkerMsg::Done { generation, result } => {
                        diag::event(&match &result {
                            Ok(outcome) => format!(
                                "pipeline done: text={} chars warning={}",
                                outcome.text.len(),
                                outcome.warning.is_some()
                            ),
                            Err(e) => format!("pipeline failed: {e}"),
                        });
                        if self.lifecycle.finish(generation) {
                            self.worker_rx = None;
                            self.finish_pipeline(result, ctx);
                        }
                    }
                }
            }
        }
        if let Some(rx) = &self.local_asr_rx {
            if let Ok(result) = rx.try_recv() {
                self.local_asr_rx = None;
                self.status = match result {
                    Ok(()) => "Offline speech model ready.".into(),
                    Err(e) => format!("Offline model download failed: {e}"),
                };
            }
        }
        if let Some(rx) = &self.insert_rx {
            if let Ok(result) = rx.try_recv() {
                diag::event(&match &result {
                    Ok(()) => "paste ok".to_string(),
                    Err(e) => format!("paste failed: {e}"),
                });
                self.insert_rx = None;
                let (flash, color) = match &result {
                    Ok(()) => ("Pasted into the focused app.", theme::ACCENT_HOVER),
                    Err(_) => ("Paste failed — use Copy in the window.", theme::DANGER_TEXT),
                };
                self.status = match result {
                    Ok(()) => "Inserted into the focused app.".into(),
                    Err(e) => format!("{e} The text is kept in the result box — use Copy instead."),
                };
                self.set_tray_status("ready");
                self.flash_overlay(flash, color);
            }
        }
    }

    fn finish_pipeline(&mut self, result: Result<pipeline::Outcome>, _ctx: &egui::Context) {
        self.set_tray_status("ready");
        match result {
            Ok(outcome) => {
                self.start_typing(outcome.text.clone(), true);
                self.raw_transcript = outcome.raw.clone();
                let is_edit_failure =
                    outcome.warning.is_some() && !self.edit_source.trim().is_empty();
                if outcome.text.is_empty() {
                    self.status = "Nothing to insert (empty or silent transcript).".into();
                    self.flash_overlay("Nothing to insert (empty or silent).", theme::TEXT_MUTED);
                    return;
                }
                if self.config.save_history && self.history_ok && !is_edit_failure {
                    if self.history.append(&outcome.text).is_ok() {
                        let _ = self.history.save(&self.history_path);
                    }
                }
                if let Some(warning) = &outcome.warning {
                    self.status = warning.clone();
                    self.flash_overlay(
                        "Warning — check the window for details.",
                        theme::DANGER_TEXT,
                    );
                    return;
                }
                // Paste into whichever app has focus right now — the Notype
                // window may be open in the background or hidden. Skip only
                // when Notype itself is focused, so text cannot land in its
                // own fields.
                let other_app_focused =
                    self.window_hidden || !insertion::foreground_is_own_process();
                if self.config.automatic_insertion && other_app_focused && !is_edit_failure {
                    self.status = "Pasting into the focused app…".into();
                    self.spawn_insert(outcome.text.clone(), self.config.insert_original_field);
                } else {
                    self.status = "Done — review the result, then Copy or Paste.".into();
                    self.flash_overlay("Done — result ready in the window.", theme::ACCENT_HOVER);
                }
            }
            Err(e) => {
                self.status = e.to_string();
                self.flash_overlay(
                    "Error — check the status in the window.",
                    theme::DANGER_TEXT,
                );
            }
        }
    }
}

impl eframe::App for App {
    fn update(&mut self, ctx: &egui::Context, _frame: &mut eframe::Frame) {
        if ctx.input(|i| i.viewport().close_requested()) {
            if self.quitting {
            } else if self.config.run_in_background {
                ctx.send_viewport_cmd(egui::ViewportCommand::CancelClose);
                ctx.send_viewport_cmd(egui::ViewportCommand::Visible(false));
                self.window_hidden = true;
            } else {
                self.quitting = true;
            }
        }

        self.poll_events(ctx);
        // Keep the Windows Run key in sync with the launch-at-login setting.
        if self.launch_at_login_synced != self.config.launch_at_login {
            self.launch_at_login_synced = self.config.launch_at_login;
            sync_launch_at_login(self.config.launch_at_login);
        }
        self.capture_shortcut(ctx);
        self.pump_typing();

        let mut intent_toggle = false;
        let mut intent_cancel = false;
        let mut intent_copy = false;
        let mut intent_paste = false;
        let mut intent_refresh = false;
        let mut intent_shortcuts: Option<bool> = None;
        let mut intent_save = false;
        let mut intent_delete_keys = false;
        let mut intent_clear_history = false;
        let mut intent_quit = false;
        let mut intent_local_asr = false;

        // Fixed header: full-width violet bar (no top notch gap on Windows).
        egui::TopBottomPanel::top("notype_header")
            .frame(theme::header_frame())
            .show_separator_line(false)
            .show(ctx, |ui| {
                ui.horizontal_wrapped(|ui| {
                    ui.label(
                        egui::RichText::new("Notype")
                            .font(egui::FontId::new(theme::FONT_HEADING, theme::serif()))
                            .color(theme::HEADER_TEXT),
                    );
                    ui.add_space(theme::SPACE_SM);
                    theme::badge_frame().show(ui, |ui| {
                        ui.label(
                            egui::RichText::new("Windows development")
                                .font(egui::FontId::new(theme::FONT_BADGE, theme::typewriter()))
                                .color(theme::TEXT_PRIMARY),
                        );
                    });
                });
            });

        // Fixed footer: status banner + disclaimer, both wrapped at any width/DPI.
        egui::TopBottomPanel::bottom("notype_footer")
            .frame(theme::footer_frame())
            .show(ctx, |ui| {
                ui.set_width(ui.available_width());
                theme::banner_frame().show(ui, |ui| {
                    ui.set_width(ui.available_width());
                    wrapped(ui, &self.status, theme::INFO_TEXT, theme::FONT_INFO);
                });
                ui.add_space(theme::SPACE_SM);
                wrapped(
                    ui,
                    "Notype for Windows is a development build. Automatic paste sends the result to the app with focus when dictation ends (like Win+H). It is skipped when this window has focus.",
                    theme::TEXT_MUTED,
                    theme::FONT_FOOTER,
                );
            });

        egui::CentralPanel::default()
            .frame(
                egui::Frame::none().fill(theme::BG_PANEL).inner_margin(
                    egui::Margin::symmetric(theme::WINDOW_MARGIN, theme::WINDOW_MARGIN),
                ),
            )
            .show(ctx, |ui| {
                egui::ScrollArea::vertical()
                    .auto_shrink([false, false])
                    .show(ui, |ui| {
                        // Privacy notice at top
                        info_box(ui, "Privacy: API keys are stored in Windows Credential Manager and never uploaded. Recordings and transcripts are sent only to your configured provider URL (default: api.groq.com). No telemetry, no Notype server.");

                        // Guided setup checklist: shows what is done and what is next.
                        theme::card_frame().show(ui, |ui| {
                            ui.set_width(ui.available_width());
                            section_header(ui, "Getting started");
                            let steps = [
                                (self.key_saved, "Save an API key for your provider"),
                                (
                                    !self.config.microphone.is_empty() || !self.devices.is_empty(),
                                    "Refresh microphones and pick an input",
                                ),
                                (self.shortcuts_on, "Enable global shortcuts"),
                                (
                                    !self.transcript.is_empty() || !self.history.entries.is_empty(),
                                    "Dictate your first result",
                                ),
                            ];
                            for (done, text) in steps {
                                ui.horizontal_wrapped(|ui| {
                                    let mark = if done { "✔" } else { "•" };
                                    let color = if done {
                                        theme::ACCENT_HOVER
                                    } else {
                                        theme::TEXT_MUTED
                                    };
                                    ui.label(
                                        egui::RichText::new(mark)
                                            .size(theme::FONT_INFO)
                                            .color(color),
                                    );
                                    wrapped(ui, text, color, theme::FONT_INFO);
                                });
                            }
                            // Mascot in the onboarding card
                            egui::Frame::none()
                                .fill(theme::BG_INPUT)
                                .rounding(egui::Rounding::same(8.0))
                                .show(ui, |ui| {
                                    let painter = ui.painter();
                                    let size = 32.0;
                                    let center = ui.available_size().x / 2.0;
                                    // Simple notype mascot face
                                    painter.circle(egui::pos2(center, size / 2.0 + 4.0), size / 2.0, theme::BG_PANEL, egui::Stroke::new(1.0, theme::TEXT_PRIMARY));
                                    painter.circle(egui::pos2(center - 6.0, size / 2.0 - 2.0), 2.0, theme::TEXT_PRIMARY, egui::Stroke::NONE); // left eye
                                    painter.circle(egui::pos2(center + 6.0, size / 2.0 - 2.0), 2.0, theme::TEXT_PRIMARY, egui::Stroke::NONE); // right eye
                                    painter.line_segment([egui::pos2(center - 4.0, size / 2.0 + 4.0), egui::pos2(center + 4.0, size / 2.0 + 4.0)], egui::Stroke::new(1.0, theme::TEXT_PRIMARY)); // mouth
                                });
                            });

                        // Setup - Provider card
                        theme::card_frame().show(ui, |ui| {
                            ui.set_width(ui.available_width());
                            section_header(ui, "Setup - provider");
                            let w = field_width(ui);
                            ui.label("Transcription base URL:");
                            ui.add(egui::TextEdit::singleline(&mut self.config.transcription_url).desired_width(w).frame(true));
                            ui.add_space(theme::SPACE_SM);
                            ui.label("Cleanup base URL:");
                            ui.add(egui::TextEdit::singleline(&mut self.config.cleanup_url).desired_width(w).frame(true));
                            ui.add_space(theme::SPACE_SM);
                            ui.label("Transcription API key (blank = keep saved key):");
                            ui.add(egui::TextEdit::singleline(&mut self.transcription_key).password(true).desired_width(w).frame(true));
                            ui.add_space(theme::SPACE_SM);
                            ui.label("Cleanup API key (blank = keep saved key):");
                            ui.add(egui::TextEdit::singleline(&mut self.cleanup_key).password(true).desired_width(w).frame(true));
                            ui.add_space(theme::SPACE_SM);
                            ui.label("Transcription model:");
                            ui.add(egui::TextEdit::singleline(&mut self.config.transcription_model).desired_width(w).frame(true));
                            ui.add_space(theme::SPACE_SM);
                            ui.label("Cleanup model:");
                            ui.add(egui::TextEdit::singleline(&mut self.config.cleanup_model).desired_width(w).frame(true));
                            ui.add_space(theme::SPACE_SM);
                            ui.horizontal_wrapped(|ui| {
                                ui.label("Language (blank = auto):");
                                ui.add(egui::TextEdit::singleline(&mut self.config.language).desired_width(theme::LANGUAGE_FIELD_W).frame(true));
                            });
                            ui.add_space(theme::SPACE_SM);
                            ui.label("Custom vocabulary (comma-separated names to preserve):");
                            ui.add(egui::TextEdit::singleline(&mut self.vocabulary_text).desired_width(w).frame(true));
                            ui.add_space(theme::SPACE_SM);
                            ui.label("Custom cleanup prompt (optional, appended to the contract):");
                            ui.add(egui::TextEdit::multiline(&mut self.config.custom_prompt).desired_width(w).desired_rows(3).frame(true));
                            ui.add_space(theme::SPACE_MD);
                            ui.checkbox(&mut self.config.exact_wording, "Preserve exact wording - minimal cleanup, no rewriting");
                            ui.add_space(theme::SPACE_MD);
                            ui.horizontal_wrapped(|ui| {
                                if ui.add_enabled(self.settings_readable, action_button("Save settings")).clicked() {
                                    intent_save = true;
                                }
                                if ui.add(action_button("Delete saved API keys")).clicked() {
                                    intent_delete_keys = true;
                                }
                            });
                        });

                        // Microphone card
                        theme::card_frame().show(ui, |ui| {
                            ui.set_width(ui.available_width());
                            section_header(ui, "Microphone");
                            ui.horizontal_wrapped(|ui| {
                                ui.label("Status: ");
                                ui.label(if self.devices.is_empty() { "Not refreshed" } else { "Ready" });
                                if ui.add(action_button("Refresh microphones")).clicked() {
                                    intent_refresh = true;
                                }
                            });
                            ui.add_space(theme::SPACE_SM);
                            let current = if self.config.microphone.is_empty() {
                                "System default".to_string()
                            } else {
                                self.config.microphone.clone()
                            };
                            egui::ComboBox::from_label("Input device")
                                .width(ui.available_width().min(480.0))
                                .selected_text(current)
                                .show_ui(ui, |ui| {
                                    ui.selectable_value(&mut self.config.microphone, String::new(), "System default");
                                    for device in self.devices.clone() {
                                        ui.selectable_value(&mut self.config.microphone, device.clone(), device);
                                    }
                                });
                        });

                        // Dictate card
                        theme::card_frame().show(ui, |ui| {
                            ui.set_width(ui.available_width());
                            section_header(ui, "Dictate");
                            wrapped(
                                ui,
                                &format!(
                                    "Hold {} to talk (release to stop), {} toggles, Esc cancels.",
                                    self.config.hold_shortcut, self.config.toggle_shortcut
                                ),
                                theme::TEXT_MUTED,
                                theme::FONT_INFO,
                            );
                            wrapped(ui, "Or use the buttons below.", theme::TEXT_MUTED, theme::FONT_INFO);
                            if self.config.live_dictation {
                                wrapped(ui, "Live dictation: toggle once to start, then text pastes at each pause while you keep speaking. Toggle again to stop.", theme::TEXT_MUTED, theme::FONT_INFO);
                            }
                            ui.add_space(theme::SPACE_MD);
                            let phase = self.lifecycle.phase;
                            ui.horizontal_wrapped(|ui| {
                                let label = if phase == Phase::Recording {
                                    if self.live {
                                        "Stop dictation"
                                    } else {
                                        "Stop & transcribe"
                                    }
                                } else {
                                    "Record"
                                };
                                if ui
                                    .add_enabled(
                                        phase == Phase::Idle || phase == Phase::Recording,
                                        egui::Button::new(
                                            egui::RichText::new(label)
                                                .size(theme::FONT_BUTTON)
                                                .strong()
                                                .color(theme::HEADER_TEXT),
                                        )
                                        .fill(theme::HEADER_BG)
                                        .rounding(egui::Rounding::same(theme::RADIUS_BUTTON))
                                        .min_size(egui::vec2(theme::RECORD_BTN_W, theme::RECORD_BTN_H)),
                                    )
                                    .clicked()
                                {
                                    intent_toggle = true;
                                }
                                if ui.add_enabled(self.busy(), action_button("Cancel")).clicked() {
                                    intent_cancel = true;
                                }
                                if ui.add(action_button("Copy result / Copy again")).clicked() {
                                    intent_copy = true;
                                }
                                if ui.add(action_button("Paste into focused app")).clicked() {
                                    intent_paste = true;
                                }
                                if ui.add(action_button("Open typewriter")).clicked() {
                                    self.typewriter_open = true;
                                }
                            });
                            if phase == Phase::Recording {
                                ui.add_space(theme::SPACE_SM);
                                wrapped(
                                    ui,
                                    if self.live {
                                        "● Live — speak now; text pastes at each pause."
                                    } else {
                                        "● Recording — speak now (120 s max)."
                                    },
                                    theme::DANGER_TEXT,
                                    theme::FONT_INFO,
                                );
                            } else if phase != Phase::Idle {
                                ui.add_space(theme::SPACE_SM);
                                wrapped(ui, "Working… transcribing / cleaning up.", theme::WORKING_TEXT, theme::FONT_INFO);
                            }
                            ui.add_space(theme::SPACE_LG);
                            let w = field_width(ui);
                            ui.horizontal_wrapped(|ui| {
                                ui.label("Result · review before copying:");
                                if !self.type_queue.is_empty() {
                                    // Blinking type guide, as on the macOS typewriter.
                                    let time = ui.input(|i| i.time);
                                    if (time * 2.0) as i64 % 2 == 0 {
                                        let (rect, _) = ui.allocate_exact_size(
                                            egui::vec2(8.0, 14.0),
                                            egui::Sense::hover(),
                                        );
                                        ui.painter().rect_filled(rect, 1.0, theme::HEADER_BG);
                                    }
                                }
                            });
                            ui.add(
                                egui::TextEdit::multiline(&mut self.transcript)
                                    .desired_width(w)
                                    .desired_rows(6)
                                    .hint_text("Your cleaned transcript appears here.")
                                    .frame(true),
                            );
                            ui.add_space(theme::SPACE_MD);
                            ui.label("Raw transcription · recovery:");
                            ui.add(
                                egui::TextEdit::multiline(&mut self.raw_transcript)
                                    .desired_width(w)
                                    .desired_rows(3)
                                    .hint_text("The unprocessed transcript appears here.")
                                    .frame(true),
                            );
                        });

                        // Edit Mode card
                        theme::card_frame().show(ui, |ui| {
                            ui.set_width(ui.available_width());
                            section_header(ui, "Edit Mode");
                            let w = field_width(ui);
                            wrapped(ui, "Edit Mode source (optional): paste text here, then dictate an editing instruction.", theme::TEXT_PRIMARY, theme::FONT_BODY);
                            ui.add(egui::TextEdit::multiline(&mut self.edit_source).desired_width(w).desired_rows(3).frame(true));
                            let captured = self.edit_selection.clone();
                            if let Some(sel) = captured {
                                let sel_len = sel.chars().count();
                                ui.horizontal_wrapped(|ui| {
                                    if ui
                                        .add(action_button("Use text selected at recording start"))
                                        .clicked()
                                    {
                                        self.edit_source = sel;
                                        self.status =
                                            "Captured selection loaded as the Edit Mode source."
                                                .into();
                                    }
                                });
                                wrapped(
                                    ui,
                                    &format!(
                                        "{sel_len} chars were selected in the target app when the last recording started."
                                    ),
                                    theme::TEXT_MUTED,
                                    theme::FONT_FOOTER,
                                );
                            }
                            ui.add_space(theme::SPACE_MD);
                            wrapped(ui, "Spelling context (optional): only text you enter here is sent with cleanup.", theme::TEXT_PRIMARY, theme::FONT_BODY);
                            ui.add(egui::TextEdit::multiline(&mut self.context_text).desired_width(w).desired_rows(2).frame(true));
                        });

                        // Audio & shortcuts card
                        theme::card_frame().show(ui, |ui| {
                            ui.set_width(ui.available_width());
                            section_header(ui, "Audio & shortcuts");
                            let w = field_width(ui);
                            ui.label("Hold-to-talk preferred shortcut:");
                            ui.add(egui::TextEdit::singleline(&mut self.config.hold_shortcut).desired_width(w).frame(true));
                            ui.horizontal_wrapped(|ui| {
                                let label = if self.capture == Some(Capture::Hold) {
                                    "Press the keys now (Esc cancels)"
                                } else {
                                    "Record hold shortcut"
                                };
                                if ui.add(action_button(label)).clicked() {
                                    self.capture = Some(Capture::Hold);
                                }
                            });
                            ui.add_space(theme::SPACE_SM);
                            ui.label("Toggle preferred shortcut:");
                            ui.add(egui::TextEdit::singleline(&mut self.config.toggle_shortcut).desired_width(w).frame(true));
                            ui.horizontal_wrapped(|ui| {
                                let label = if self.capture == Some(Capture::Toggle) {
                                    "Press the keys now (Esc cancels)"
                                } else {
                                    "Record toggle shortcut"
                                };
                                if ui.add(action_button(label)).clicked() {
                                    self.capture = Some(Capture::Toggle);
                                }
                            });
                            ui.add_space(theme::SPACE_MD);
                            let mut on = self.shortcuts_on;
                            if ui.checkbox(&mut on, "Enable global shortcuts").changed() {
                                intent_shortcuts = Some(on);
                            }
                            if self.shortcuts_on {
                                wrapped(
                                    ui,
                                    &format!(
                                        "Shortcuts on: hold {} to talk, {} to toggle.",
                                        self.config.hold_shortcut, self.config.toggle_shortcut
                                    ),
                                    theme::TEXT_MUTED,
                                    theme::FONT_INFO,
                                );
                            }
                            ui.add_space(theme::SPACE_MD);
                            ui.checkbox(&mut self.config.automatic_insertion, "Automatically paste into the focused app");
                            wrapped(ui, "Like Win+H: put the cursor in any text field, use the shortcut, and the result is pasted there. Skipped when this window has focus.", theme::TEXT_MUTED, theme::FONT_FOOTER);
                            ui.checkbox(&mut self.config.insert_original_field, "Insert into the original field");
                            wrapped(ui, "Paste back into the app and field that was focused when you started dictating, even if you switched windows. Off = paste into whatever is focused now; if the original window is gone, the paste is skipped.", theme::TEXT_MUTED, theme::FONT_FOOTER);
                            ui.checkbox(&mut self.config.context_aware, "Context-aware cleanup (sends focused app info)");
                            wrapped(ui, "Adds the focused app's name, window title and field name to the cleanup request so names and terms are spelled correctly. This is sent to your provider — off by default.", theme::TEXT_MUTED, theme::FONT_FOOTER);
                            ui.checkbox(&mut self.config.edit_selection, "Edit Mode: use selected text automatically");
                            wrapped(ui, "When you start dictating with text selected in another app, Edit Mode uses that selection as its source — no need to paste it manually first.", theme::TEXT_MUTED, theme::FONT_FOOTER);
                            ui.checkbox(&mut self.config.preserve_clipboard, "Preserve clipboard after paste");
                            wrapped(ui, "Leave the dictated text on the clipboard after an automatic paste instead of restoring the previous contents.", theme::TEXT_MUTED, theme::FONT_FOOTER);
                            ui.checkbox(&mut self.config.launch_at_login, "Launch Notype at login");
                            wrapped(ui, "Start Notype automatically when you sign in to Windows.", theme::TEXT_MUTED, theme::FONT_FOOTER);
                            ui.checkbox(&mut self.config.alert_sounds, "Play alert sounds");
                            wrapped(ui, "Play a short beep on errors and cancellations.", theme::TEXT_MUTED, theme::FONT_FOOTER);
                            ui.checkbox(&mut self.config.keep_bluetooth_mic_ready, "Keep Bluetooth microphone ready");
                            wrapped(ui, "Warm up a Hands-Free Bluetooth microphone so the first recording is not clipped.", theme::TEXT_MUTED, theme::FONT_FOOTER);
                            ui.checkbox(&mut self.config.double_tap_to_toggle, "Double-tap Hold to Talk to lock recording");
                            wrapped(ui, "Double-tap the hold shortcut to keep recording after you release the key. Press the shortcut again to stop.", theme::TEXT_MUTED, theme::FONT_FOOTER);
                            ui.checkbox(&mut self.config.frosted_glass, "Frosted glass / blur behind windows");
                            wrapped(ui, "Apply Windows DWM blur behind the main window when enabled.", theme::TEXT_MUTED, theme::FONT_FOOTER);
                            ui.checkbox(&mut self.config.live_dictation, "Live dictation — paste text while you speak");
                            ui.checkbox(&mut self.config.typing_sound, "Typewriter sound while text is typed");
                            wrapped(ui, "One toggle starts a live session. Each pause is transcribed and pasted at the cursor; the next toggle stops it. Edit Mode always uses the normal single-result flow.", theme::TEXT_MUTED, theme::FONT_FOOTER);
                            ui.checkbox(&mut self.config.local_fallback, "Offline fallback — on-device Whisper when the provider fails");
                            wrapped(ui, "If the cloud provider errors (rate limit, network), the recording is transcribed locally instead. Requires the offline model below; cleanup still uses the cloud.", theme::TEXT_MUTED, theme::FONT_FOOTER);
                            ui.horizontal_wrapped(|ui| {
                                let busy = self.local_asr_rx.is_some();
                                let ready = local_asr::ready();
                                let label = if busy {
                                    "Downloading offline model…"
                                } else if ready {
                                    "Offline model ready"
                                } else {
                                    "Download offline speech model (~180 MB)"
                                };
                                if ui
                                    .add_enabled(!busy && !ready, action_button(label))
                                    .clicked()
                                {
                                    intent_local_asr = true;
                                }
                                wrapped(ui, &local_asr::status_text(), theme::TEXT_MUTED, theme::FONT_INFO);
                            });
                            ui.checkbox(&mut self.config.run_in_background, "Keep running when the window is closed");
                            ui.checkbox(&mut self.config.recording_popup, "Show floating recording overlay at the top of the screen");
                            ui.checkbox(&mut self.config.save_history, "Save final text locally (up to 100 results; no audio)");
                        });

                        // History card
                        theme::card_frame().show(ui, |ui| {
                            ui.set_width(ui.available_width());
                            section_header(ui, "History");
                            if self.history.entries.is_empty() {
                                wrapped(
                                    ui,
                                    "No history yet. Turn on \"Save final text locally\" to keep results.",
                                    theme::TEXT_MUTED,
                                    theme::FONT_INFO,
                                );
                            }
                            let mut copy_entry: Option<String> = None;
                            let mut retry_entry: Option<String> = None;
                            let mut delete_entry: Option<usize> = None;
                            egui::ScrollArea::vertical()
                                .max_height(280.0)
                                .auto_shrink([false, true])
                                .show(ui, |ui| {
                                    ui.set_width(ui.available_width());
                                    for (index, entry) in self.history.entries.iter().enumerate() {
                                        ui.add(egui::Separator::default().spacing(theme::SPACE_XS));
                                        ui.horizontal_wrapped(|ui| {
                                            ui.label(
                                                egui::RichText::new(format!(
                                                    "{} (Unix seconds)",
                                                    entry.timestamp
                                                ))
                                                .size(theme::FONT_FOOTER)
                                                .color(theme::TEXT_MUTED),
                                            );
                                            if ui.add(action_button("Copy")).clicked() {
                                                copy_entry = Some(entry.text.clone());
                                            }
                                            if ui.add(action_button("Retry")).clicked() {
                                                retry_entry = Some(entry.text.clone());
                                            }
                                            if ui.add(action_button("Delete")).clicked() {
                                                delete_entry = Some(index);
                                            }
                                        });
                                        wrapped(
                                            ui,
                                            &entry.text,
                                            theme::TEXT_PRIMARY,
                                            theme::FONT_INFO,
                                        );
                                    }
                                });
                            if let Some(text) = copy_entry {
                                self.status = match insertion::copy_text(&text) {
                                    Ok(()) => "History entry copied.".into(),
                                    Err(e) => e.to_string(),
                                };
                            }
                            if let Some(text) = retry_entry {
                                self.start_typing(text, true);
                                self.raw_transcript.clear();
                                self.status =
                                    "History entry loaded into the Result box.".into();
                            }
                            if let Some(index) = delete_entry {
                                if index < self.history.entries.len() {
                                    self.history.entries.remove(index);
                                    let _ = self.history.save(&self.history_path);
                                    self.status = "History entry deleted.".into();
                                }
                            }
                            ui.add_space(theme::SPACE_MD);
                            ui.horizontal_wrapped(|ui| {
                                if ui
                                    .add_enabled(
                                        self.history_ok && !self.history.entries.is_empty(),
                                        action_button("Export history to text file"),
                                    )
                                    .clicked()
                                {
                                    self.export_history();
                                }
                                if ui
                                    .add_enabled(
                                        self.history_ok && !self.history.entries.is_empty(),
                                        action_button("Clear all history"),
                                    )
                                    .clicked()
                                {
                                    intent_clear_history = true;
                                }
                            });
                        });

                        // About card
                        theme::card_frame().show(ui, |ui| {
                            ui.set_width(ui.available_width());
                            section_header(ui, "About");
                            wrapped(ui, "Notype for Windows", theme::TEXT_PRIMARY, theme::FONT_BODY);
                            wrapped(ui, "Development build 0.1.0 · MIT license", theme::TEXT_MUTED, theme::FONT_INFO);
                            wrapped(ui, "A native Rust client with direct provider communication.", theme::TEXT_PRIMARY, theme::FONT_BODY);
                            ui.add_space(theme::SPACE_MD);
                            info_box(ui, "No telemetry, analytics, update polling or Notype server.");
                            info_box(ui, "This build is not release-ready. Global shortcuts use a low-level keyboard hook; automatic insertion is a Ctrl+V paste into the app with focus after dictation (skipped when Notype has focus) and depends on the focused field. Live dictation transcribes each pause separately (transcription only, no cleanup); original-field insertion remains pending.");
                            wrapped(ui, "Based on Notype by its upstream contributors. See docs/windows/STATUS.md for verification and release blockers.", theme::TEXT_MUTED, theme::FONT_FOOTER);
                            ui.add_space(theme::SPACE_MD);
                            if ui.add(action_button("Quit Notype")).clicked() {
                                intent_quit = true;
                            }
                        });
                    });
            });

        if intent_toggle {
            self.toggle_dictation();
        }
        if intent_cancel {
            self.cancel();
        }
        if intent_copy {
            if self.transcript.is_empty() {
                self.status = "No result to copy yet.".into();
            } else {
                self.status = match insertion::copy_text(&self.transcript) {
                    Ok(()) => "Copied to the clipboard.".into(),
                    Err(e) => e.to_string(),
                };
            }
        }
        if intent_paste {
            self.paste_result();
        }
        if intent_refresh {
            self.devices = input_devices().unwrap_or_default();
            if self.devices.is_empty() {
                self.status =
                    "No input devices found. Check the microphone and Windows privacy settings."
                        .into();
            }
        }
        if let Some(on) = intent_shortcuts {
            self.set_shortcuts(on);
        }
        if intent_save {
            self.save_settings();
        }
        if intent_delete_keys {
            self.delete_keys();
        }
        if intent_clear_history {
            self.history = History::default();
            self.status = match self.history.save(&self.history_path) {
                Ok(()) => "History cleared.".into(),
                Err(e) => e.to_string(),
            };
        }
        if intent_local_asr {
            let (tx, rx): (Sender<Result<()>>, Receiver<Result<()>>) = channel();
            self.local_asr_rx = Some(rx);
            self.status = "Downloading the offline speech model (~180 MB, once)…".into();
            let wake = self.ctx.clone();
            std::thread::spawn(move || {
                let _ = tx.send(local_asr::ensure());
                wake.request_repaint();
            });
        }
        if intent_quit {
            self.quit(ctx);
        }

        self.show_overlay(ctx);
        self.show_typewriter(ctx);
        self.show_letters_window(ctx);
        self.show_mini_typewriter(ctx);

        // Repaint only while a timer or animation is needed (typewriter
        // reveal, elapsed time, pulsing dot, recording watchdog, progress
        // dots, paste in flight). At rest the app does not redraw: tray
        // clicks, hotkeys, worker results and paste results wake the UI
        // directly via request_repaint().
        if !self.type_queue.is_empty() {
            // Wake exactly when the next character is due (~33/s), not at a
            // fixed display rate: fewer full-UI frames means less CPU while
            // a long transcript types out.
            let wait = self
                .type_tick
                .saturating_duration_since(Instant::now())
                .max(Duration::from_millis(1));
            ctx.request_repaint_after(wait);
        } else if self.overlay_busy() {
            ctx.request_repaint_after(Duration::from_millis(120));
        } else if self.shortcuts_on {
            // Keep the UI loop spinning so global shortcut events queued
            // by the hook thread are picked up even while a child window
            // (like the Typewriter) has focus.
            ctx.request_repaint_after(Duration::from_millis(200));
        }
    }
}

/// Background worker for live dictation. It keeps one HTTP client for the
/// whole session, so chunks do not pay a new connection setup each time.
/// Chunks are processed in order and one at a time, so pastes stay in order.
fn spawn_live_worker(
    chunks: Receiver<LiveChunk>,
    results: Sender<(u64, Result<(String, bool)>)>,
    config: Config,
    cancelled: Arc<AtomicBool>,
    wake: egui::Context,
) {
    std::thread::spawn(move || {
        let mut provider: Option<FallbackProvider> = None;
        while let Ok(chunk) = chunks.recv() {
            if cancelled.load(Ordering::Acquire) {
                continue;
            }
            let result = (|| -> Result<(String, bool)> {
                if provider.is_none() {
                    let key = security::load(&config.transcription_url)?;
                    let http = HttpProvider::new(config.clone(), key, String::new())?;
                    provider = Some(FallbackProvider::new(http, config.clone()));
                }
                let provider = provider.as_ref().expect("live provider is built");
                if cancelled.load(Ordering::Acquire) {
                    return Err(Error::Cancelled);
                }
                // Live chunks use transcription only: cleanup would rewrite
                // each piece and add latency.
                let text = provider.transcribe(chunk.audio)?.trim().to_owned();
                if text.is_empty() {
                    return Ok((text, false));
                }
                if cancelled.load(Ordering::Acquire) {
                    return Err(Error::Cancelled);
                }
                let to_paste = if chunk.join_space {
                    format!(" {text}")
                } else {
                    text.clone()
                };
                let pasted = chunk.paste && insertion::paste_preserve(&to_paste, config.preserve_clipboard).is_ok();
                Ok((text, pasted))
            })();
            let rate_limited = matches!(result, Err(Error::Http(429)));
            let _ = results.send((chunk.generation, result));
            wake.request_repaint();
            if rate_limited {
                // Slow down instead of hammering the provider.
                std::thread::sleep(Duration::from_secs(8));
            }
        }
    });
}

/// Add or remove Notype from the Windows "Run" key so it starts at login.
fn sync_launch_at_login(enabled: bool) {
    let exe = std::env::current_exe().unwrap_or_default();
    let exe_str = exe.to_string_lossy();
    let key = r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run";
    let value_name = "Notype";
    if enabled {
        let _ = std::process::Command::new("reg")
            .args(["add", key, "/v", value_name, "/t", "REG_SZ", "/d", &exe_str, "/f"])
            .output();
    } else {
        let _ = std::process::Command::new("reg")
            .args(["delete", key, "/v", value_name, "/f"])
            .output();
    }
}

/// Play a short alert beep if alert sounds are enabled.
fn alert_beep(enabled: bool) {
    if !enabled {
        return;
    }
    #[cfg(windows)]
    unsafe {
        #[link(name = "kernel32")]
        extern "system" {
            fn Beep(dw_freq: u32, dw_duration: u32) -> i32;
        }
        Beep(750, 120);
    }
}


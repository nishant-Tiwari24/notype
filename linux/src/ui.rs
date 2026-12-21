use gtk::{glib, prelude::*, Orientation};
use notype_linux::{
    capture::Capture,
    config::{app_path, vocabulary, Config},
    credentials,
    history::History,
    insertion::{Delivery, Integration, Ticket},
    pipeline::{self, Outcome},
    portal,
    provider::HttpProvider,
    recording::{Lifecycle, Phase, Watchdog},
    security,
    shortcuts::{Action, Session},
    tray, Error, Result,
};
use std::{
    cell::RefCell,
    path::PathBuf,
    rc::Rc,
    sync::{
        atomic::{AtomicBool, Ordering},
        mpsc, Arc,
    },
    time::{Duration, Instant},
};

struct State {
    config: Config,
    in_flight: bool,
    cancelled: Option<Arc<AtomicBool>>,
    saving: bool,
    portal_generation: u64,
    shortcut_bindings: Option<portal::Bindings>,
    config_path: PathBuf,
    history_path: PathBuf,
    history: History,
    lifecycle: Lifecycle,
    recorder: Option<Capture>,
    shortcuts: Session,
    started: Instant,
    watchdog: Watchdog,
    capture_ready: bool,
    selected: Option<String>,
    context: String,
    insertion: Option<Integration>,
    ticket: Option<Ticket>,
}
enum Message {
    Devices(Result<Vec<String>>),
    Processing(u64),
    Inserting(u64),
    Done(u64, Result<Outcome>, Option<Delivery>),
    Saved(Result<Box<Config>>),
    KeysDeleted(Result<()>),
    Shortcut(u64, portal::Notice),
    Tray(tray::Action),
    TrayAvailable(bool),
}
fn label(text: &str) -> gtk::Label {
    let l = gtk::Label::new(Some(text));
    l.set_wrap(true);
    l.set_wrap_mode(gtk::pango::WrapMode::WordChar);
    l.set_max_width_chars(80);
    l.set_xalign(0.0);
    l
}
fn page() -> gtk::Box {
    let b = gtk::Box::new(Orientation::Vertical, 12);
    b.set_margin_top(20);
    b.set_margin_bottom(20);
    b.set_margin_start(24);
    b.set_margin_end(24);
    b
}
fn entry(box_: &gtk::Box, title: &str, value: &str) -> gtk::Entry {
    box_.append(&label(title));
    let e = gtk::Entry::new();
    e.set_text(value);
    e.set_hexpand(true);
    box_.append(&e);
    e
}
fn editor(box_: &gtk::Box, title: &str, value: &str, height: i32) -> gtk::TextView {
    box_.append(&label(title));
    let text = gtk::TextView::new();
    text.set_wrap_mode(gtk::WrapMode::WordChar);
    text.buffer().set_text(value);
    text.set_top_margin(8);
    text.set_left_margin(8);
    text.set_right_margin(8);
    text.set_bottom_margin(8);
    let scroll = gtk::ScrolledWindow::builder()
        .min_content_height(height)
        .child(&text)
        .build();
    box_.append(&scroll);
    text
}
fn contents(text: &gtk::TextView) -> String {
    let b = text.buffer();
    b.text(&b.start_iter(), &b.end_iter(), false).into()
}
fn section(stack: &gtk::Stack, name: &str, title: &str, child: &gtk::Box) {
    let scroll = gtk::ScrolledWindow::builder()
        .hscrollbar_policy(gtk::PolicyType::Never)
        .child(child)
        .build();
    stack.add_titled(&scroll, Some(name), title);
}
fn fatal(app: &gtk::Application, message: &str) {
    let window = gtk::ApplicationWindow::builder()
        .application(app)
        .title("Notype — Startup error")
        .default_width(440)
        .default_height(180)
        .build();
    let box_ = page();
    box_.append(&label(message));
    window.set_child(Some(&box_));
    window.present();
}

fn banner(app: &gtk::Application, title: &str, body: &str, recording: bool) {
    let notification = gtk::gio::Notification::new(title);
    notification.set_body(Some(body));
    notification.set_default_action("app.show-result");
    if recording {
        notification.set_priority(gtk::gio::NotificationPriority::High);
        notification.add_button("Stop & transcribe", "app.stop-recording");
        notification.add_button("Cancel", "app.cancel-recording");
    }
    app.send_notification(Some("dictation"), &notification);
}

pub fn build(app: &gtk::Application) {
    let paths = app_path("XDG_CONFIG_HOME", ".config", "settings.json").and_then(|c| {
        Ok((
            c,
            app_path("XDG_DATA_HOME", ".local/share", "history.json")?,
        ))
    });
    let (config_path, history_path) = match paths {
        Ok(p) => p,
        Err(e) => {
            fatal(app, &e.to_string());
            return;
        }
    };
    let mut config = match Config::load(&config_path) {
        Ok(c) => c,
        Err(e) => {
            fatal(app, &e.to_string());
            return;
        }
    };
    let (history, history_error) = match History::load(&history_path) {
        Ok(h) => (h, false),
        Err(_) => (History::default(), true),
    };
    if history_error {
        config.save_history = false;
    }
    let state = Rc::new(RefCell::new(State {
        config: config.clone(),
        in_flight: false,
        cancelled: None,
        saving: false,
        portal_generation: 0,
        shortcut_bindings: None,
        config_path,
        history_path,
        history,
        lifecycle: Lifecycle::default(),
        recorder: None,
        shortcuts: Session::default(),
        started: Instant::now(),
        watchdog: Watchdog::default(),
        capture_ready: false,
        selected: None,
        context: String::new(),
        insertion: config.automatic_insertion.then(Integration::start),
        ticket: None,
    }));
    let (tx, rx) = mpsc::channel();
    let window = gtk::ApplicationWindow::builder()
        .application(app)
        .title("Notype")
        .default_width(760)
        .default_height(700)
        .build();
    let header = gtk::HeaderBar::new();
    header.set_title_widget(Some(&gtk::Label::new(Some("Notype · Linux development"))));
    let quit = gtk::Button::with_label("Quit");
    quit.set_action_name(Some("app.quit"));
    header.pack_end(&quit);
    window.set_titlebar(Some(&header));
    let outer = gtk::Box::new(Orientation::Vertical, 0);
    let status = label(if history_error {
        "History could not be loaded. Existing data has not been changed; repair it before enabling history."
    } else if config.setup_complete {
        "Ready. Use your global shortcut in a text field, or Record here for manual copy."
    } else {
        "Welcome. Configure providers in Settings, save, then record your first dictation."
    });
    status.set_margin_start(24);
    status.set_margin_end(24);
    status.set_margin_top(12);
    status.set_margin_bottom(12);
    outer.append(&status);
    let stack = gtk::Stack::new();
    stack.set_vexpand(true);
    let switcher = gtk::StackSwitcher::new();
    switcher.set_stack(Some(&stack));
    switcher.set_halign(gtk::Align::Center);
    outer.append(&switcher);
    outer.append(&stack);

    let home = page();
    home.append(&label(
        "Dictate into your applications, with every result retained for recovery.",
    ));
    let controls = gtk::Box::new(Orientation::Horizontal, 8);
    let record = gtk::Button::with_label("Record");
    record.add_css_class("suggested-action");
    let cancel = gtk::Button::with_label("Cancel");
    let copy = gtk::Button::with_label("Copy result / Copy again");
    copy.set_sensitive(false);
    controls.append(&record);
    controls.append(&cancel);
    controls.append(&copy);
    home.append(&controls);
    let output = editor(&home, "Result · review before pasting", "", 180);
    output.set_editable(false);
    let raw_output = editor(&home, "Raw transcription · recovery", "", 80);
    raw_output.set_editable(false);
    home.append(&label("Enable automatic insertion in Settings, then start with your global shortcut while a text field is focused. Supported accessible fields receive text only if focus, text and cursor stay unchanged. Otherwise use Copy and paste manually. Copy replaces the desktop clipboard; clipboard managers may retain it."));
    let selected = editor(
        &home,
        "Edit Mode source (optional): paste text here, then dictate an editing instruction",
        "",
        90,
    );
    let context = editor(
        &home,
        "Spelling context (optional): only text you enter here is sent with cleanup",
        "",
        60,
    );
    home.append(&label("Audio goes directly to the transcription provider. Cleanup sends the transcript, vocabulary, custom prompt and any text you supplied above to the cleanup provider. Automatic insertion optionally reads the focused field locally for change detection; that text is never sent to providers. No screenshots are captured."));
    section(&stack, "dictation", "Dictation", &home);

    let settings = page();
    settings.append(&label("Provider setup · OpenAI-compatible APIs"));
    let transcription_url = entry(
        &settings,
        "Transcription base URL",
        &config.transcription_url,
    );
    let transcription_model = entry(
        &settings,
        "Transcription model ID",
        &config.transcription_model,
    );
    settings.append(&label(
        "New transcription API key · blank leaves saved key unchanged",
    ));
    let transcription_key = gtk::PasswordEntry::new();
    transcription_key.set_show_peek_icon(true);
    settings.append(&transcription_key);
    let cleanup_url = entry(&settings, "Cleanup base URL", &config.cleanup_url);
    let cleanup_model = entry(&settings, "Cleanup model ID", &config.cleanup_model);
    settings.append(&label(
        "New cleanup API key · shared automatically when both URLs match",
    ));
    let cleanup_key = gtk::PasswordEntry::new();
    cleanup_key.set_show_peek_icon(true);
    settings.append(&cleanup_key);
    let language = entry(
        &settings,
        "Spoken language code · blank detects automatically",
        &config.language,
    );
    let output_language = entry(
        &settings,
        "Output language · blank preserves spoken language",
        &config.output_language,
    );
    let timeout = entry(
        &settings,
        "Request timeout in seconds (1–600)",
        &config.timeout_seconds.to_string(),
    );
    let exact = gtk::CheckButton::with_label(
        "Preserve exact wording (skip cleanup unless translating or editing)",
    );
    exact.set_active(config.exact_wording);
    settings.append(&exact);
    let prompt = editor(
        &settings,
        "Custom cleanup preferences",
        &config.custom_prompt,
        100,
    );
    let words = editor(
        &settings,
        "Custom vocabulary · one term per line",
        &config.vocabulary.join("\n"),
        100,
    );
    let history_opt =
        gtk::CheckButton::with_label("Save final text locally (up to 100 results; no audio)");
    history_opt.set_active(config.save_history && !history_error);
    history_opt.set_sensitive(!history_error);
    settings.append(&history_opt);
    let automatic_insertion =
        gtk::CheckButton::with_label("Automatically insert into supported focused text fields");
    automatic_insertion.set_active(config.automatic_insertion);
    settings.append(&automatic_insertion);
    settings.append(&label("Opt-in accessibility access: reads up to 32 KB of the focused field locally at recording start and completion to avoid overwriting changed text. Skips passwords, selections and Notype itself. No field contents are stored or sent to providers. Browser fields and sandboxed apps may not support insertion; results remain available for Copy. Edit Mode always requires manual replacement."));
    let background = gtk::CheckButton::with_label("Keep running when the window is closed");
    background.set_active(config.run_in_background);
    settings.append(&background);
    let popup = gtk::CheckButton::with_label("Show recording and progress banners");
    popup.set_active(config.recording_popup);
    settings.append(&popup);
    settings.append(&label("Native desktop banners provide Stop and Cancel without taking focus from your application. Your desktop controls their placement and duration; Do Not Disturb may hide them."));
    settings.append(&label("History is off by default. Turning it off stops future saves; use Clear history to delete existing entries. API keys use the desktop Secret Service. No plaintext fallback."));
    let save = gtk::Button::with_label("Save settings and credentials");
    settings.append(&save);
    let delete_keys = gtk::Button::with_label("Delete keys for these saved providers");
    settings.append(&delete_keys);
    section(&stack, "settings", "Settings", &settings);

    let integration = page();
    let backend = gtk::gdk::Display::default()
        .map(|d| d.type_().name().to_string())
        .unwrap_or_default();
    integration.append(&label(if backend.contains("Wayland") { "Wayland connection · Portal shortcuts and optional accessibility insertion. Support depends on your desktop and destination app." } else { "X11 connection · Portal shortcuts and optional accessibility insertion. Support depends on your desktop and destination app." }));
    let insertion_status = label("Automatic insertion is off.");
    integration.append(&insertion_status);
    integration.append(&label(
        "Microphone · ALSA devices and installed PulseAudio/PipeWire ALSA plugins",
    ));
    let mic = gtk::ComboBoxText::new();
    mic.append(Some(""), "System default");
    mic.set_active_id(Some(""));
    integration.append(&mic);
    let refresh = gtk::Button::with_label("Refresh microphones");
    integration.append(&refresh);
    refresh.connect_clicked({
        let tx = tx.clone();
        move |button| {
            button.set_sensitive(false);
            let tx = tx.clone();
            std::thread::spawn(move || {
                let _ = tx.send(Message::Devices(notype_linux::audio::devices()));
            });
        }
    });
    if !config.microphone.is_empty() {
        mic.append(Some(&config.microphone), &config.microphone);
        mic.set_active_id(Some(&config.microphone));
    }
    let hold = entry(
        &integration,
        "Hold-to-talk preferred shortcut",
        &config.hold_shortcut,
    );
    let toggle = entry(
        &integration,
        "Toggle preferred shortcut",
        &config.toggle_shortcut,
    );
    integration.append(&label("Save preferences before enabling shortcuts. The desktop may keep previously approved bindings instead of these suggestions; the actual assigned combinations appear below. Change existing bindings in your desktop's shortcut settings. Some desktops do not support GlobalShortcuts; use Record there. Registration is never requested on startup."));
    let shortcut_button = gtk::Button::with_label("Enable global shortcuts…");
    integration.append(&shortcut_button);
    let shortcut_status = label("Global shortcuts are disabled.");
    integration.append(&shortcut_status);
    let tray_status = label("Connecting desktop indicator…");
    integration.append(&tray_status);
    integration.append(&label("Closing the window keeps dictation running by default. Reopen Notype from the application launcher or indicator; choose Quit to exit. Enable global shortcuts each time you launch. Recordings are limited to two minutes. No automatic launch at login."));
    section(&stack, "desktop", "Audio & shortcuts", &integration);

    let history_page = page();
    let history_text = editor(
        &history_page,
        "Local final-text history · newest first",
        "",
        340,
    );
    history_text.set_editable(false);
    let refresh_history = gtk::Button::with_label("Refresh history");
    let clear_history = gtk::Button::with_label("Clear all history");
    history_page.append(&refresh_history);
    history_page.append(&clear_history);
    section(&stack, "history", "History", &history_page);
    let about = page();
    about.append(&label("Notype for Linux\nDevelopment build 0.1.0 · MIT license\nA native GTK4 client with direct provider communication.\n\nNo telemetry, analytics, update polling or Notype server.\n\nThis build is not release-ready. Global shortcuts depend on portal support; accessibility insertion depends on the target app. Automatic selection/context capture, realtime transcription and cross-window original-field insertion remain pending.\n\nBased on Notype by its upstream contributors. See docs/linux/STATUS.md for verification and release blockers."));
    section(&stack, "about", "About", &about);
    if !config.setup_complete {
        stack.set_visible_child_name("settings");
    }
    window.set_child(Some(&outer));
    let show = gtk::gio::SimpleAction::new("show-result", None);
    let weak = window.downgrade();
    let result_stack = stack.clone();
    show.connect_activate(move |_, _| {
        if let Some(window) = weak.upgrade() {
            result_stack.set_visible_child_name("dictation");
            window.present();
        }
    });
    app.add_action(&show);
    window.present();

    let on_record: Rc<dyn Fn()> = Rc::new({
        let app = app.clone();
        let state = state.clone();
        let status = status.clone();
        let tx = tx.clone();
        let record = record.clone();
        let selected = selected.clone();
        let context = context.clone();
        move || {
            let mut s = state.borrow_mut();
            if s.in_flight || s.saving {
                return;
            }
            if s.lifecycle.phase == Phase::Idle {
                if !s.config.setup_complete {
                    s.shortcuts.reset();
                    status.set_text("Save provider settings before recording.");
                    return;
                }
                let selection = contents(&selected);
                let supplied_context = contents(&context);
                if selection.len() > 32000 || supplied_context.len() > 8000 {
                    s.shortcuts.reset();
                    status.set_text("Edit source or context exceeds its limit.");
                    return;
                }
                match Capture::start(&s.config.microphone) {
                    Ok(recorder) => {
                        s.recorder = Some(recorder);
                        s.lifecycle.start();
                        s.started = Instant::now();
                        s.watchdog = Watchdog::default();
                        s.capture_ready = false;
                        s.selected = if selection.trim().is_empty() {
                            None
                        } else {
                            Some(selection)
                        };
                        s.context = supplied_context;
                        s.ticket = if s.selected.is_none() {
                            s.insertion.as_ref().and_then(Integration::prepare)
                        } else {
                            None
                        };
                        record.set_label("Stop & transcribe");
                        status.set_text(
                            "Opening microphone… Stop to send audio to your configured provider.",
                        );
                        if s.config.recording_popup {
                            banner(
                                &app,
                                "Notype · Opening microphone",
                                "Preparing dictation…",
                                true,
                            );
                        }
                    }
                    Err(e) => {
                        s.shortcuts.reset();
                        status.set_text(&e.to_string());
                    }
                }
            } else if s.lifecycle.phase == Phase::Recording {
                let generation = s.lifecycle.stop().unwrap();
                s.in_flight = true;
                let cancelled = Arc::new(AtomicBool::new(false));
                s.cancelled = Some(cancelled.clone());
                let recorder = s.recorder.take().unwrap();
                let config = s.config.clone();
                let selected = s.selected.take();
                let context = std::mem::take(&mut s.context);
                let ticket = s.ticket.take();
                let tx = tx.clone();
                record.set_sensitive(false);
                status.set_text("Transcribing…");
                if s.config.recording_popup {
                    banner(
                        &app,
                        "Notype · Transcribing",
                        "Processing your recording…",
                        false,
                    );
                }
                std::thread::spawn(move || {
                    let result = (|| {
                        let audio = recorder.stop()?;
                        if cancelled.load(Ordering::Acquire) {
                            return Err(Error::Cancelled);
                        }
                        let a = security::load(&config.transcription_url)?;
                        if cancelled.load(Ordering::Acquire) {
                            return Err(Error::Cancelled);
                        }
                        let b = if config.exact_wording
                            && config.output_language.is_empty()
                            && selected.is_none()
                        {
                            String::new()
                        } else {
                            security::load(&config.cleanup_url)?
                        };
                        let provider = HttpProvider::new(config.clone(), a, b)?;
                        pipeline::run_cancellable(
                            &provider,
                            &config,
                            audio,
                            selected.as_deref(),
                            &context,
                            || {
                                let _ = tx.send(Message::Processing(generation));
                            },
                            &cancelled,
                        )
                    })();
                    let delivery = match &result {
                        Ok(outcome)
                            if config.automatic_insertion
                                && selected.is_none()
                                && outcome.warning.is_none()
                                && !outcome.text.is_empty() =>
                        {
                            let _ = tx.send(Message::Inserting(generation));
                            Some(match ticket {
                                Some(ticket) => {
                                    ticket.deliver(outcome.text.clone(), cancelled.clone())
                                }
                                None => Delivery::Unavailable,
                            })
                        }
                        _ => None,
                    };
                    let _ = tx.send(Message::Done(generation, result, delivery));
                });
            }
        }
    });
    record.connect_clicked({
        let run = on_record.clone();
        let state = state.clone();
        move |_| {
            let idle = state.borrow().lifecycle.phase == Phase::Idle;
            run();
            if idle && state.borrow().lifecycle.phase == Phase::Recording {
                state.borrow_mut().shortcuts.begin_manual();
            }
        }
    });
    cancel.connect_clicked({ let state = state.clone(); let record = record.clone(); let status = status.clone(); let app = app.clone(); move |_| {
        let mut s = state.borrow_mut();
        if s.lifecycle.phase == Phase::Idle && !s.in_flight { return; }
        s.recorder = None; s.ticket = None;
        if let Some(cancelled) = &s.cancelled { cancelled.store(true, Ordering::Release); }
        s.lifecycle.cancel(); s.shortcuts.reset(); s.selected = None; s.context.clear();
        record.set_sensitive(!s.in_flight && !s.saving); record.set_label("Record");
        app.withdraw_notification("dictation");
        status.set_text(if s.in_flight { "Cancelled. Waiting for outstanding work. A request already sent may finish; an insertion already sent cannot be recalled. Check the destination before copying again." } else { "Recording cancelled. No audio was sent." });
    }});
    for name in ["toggle-recording", "stop-recording", "cancel-recording"] {
        let action = gtk::gio::SimpleAction::new(name, None);
        let state = state.clone();
        let record = record.clone();
        let cancel = cancel.clone();
        action.connect_activate(move |_, _| match name {
            "cancel-recording" => cancel.emit_clicked(),
            "stop-recording" if state.borrow().lifecycle.phase != Phase::Recording => {}
            _ => record.emit_clicked(),
        });
        app.add_action(&action);
    }
    copy.connect_clicked({ let output = output.clone(); let status = status.clone(); move |_| { let text = contents(&output); if !text.is_empty() { if let Some(display) = gtk::gdk::Display::default() { display.clipboard().set_text(&text); status.set_text("Clipboard offered. Focus your destination and paste; insertion is not confirmed. Keep Notype open until pasted."); } } }});
    let mic_for_save = mic.clone();
    save.connect_clicked({
        let state = state.clone();
        let tx = tx.clone();
        let status = status.clone();
        let save = save.clone();
        let history_opt = history_opt.clone();
        move |_| {
            if state.borrow().lifecycle.phase != Phase::Idle
                || state.borrow().in_flight
                || state.borrow().saving
            {
                status.set_text(
                    "Wait for dictation or credential work to finish before saving settings.",
                );
                return;
            }
            let mut config = state.borrow().config.clone();
            config.transcription_url = transcription_url.text().trim().trim_end_matches('/').into();
            config.cleanup_url = cleanup_url.text().trim().trim_end_matches('/').into();
            config.transcription_model = transcription_model.text().trim().into();
            config.cleanup_model = cleanup_model.text().trim().into();
            config.language = language.text().trim().into();
            config.output_language = output_language.text().trim().into();
            config.timeout_seconds = timeout.text().parse().unwrap_or(0);
            config.exact_wording = exact.is_active();
            config.custom_prompt = contents(&prompt);
            config.vocabulary = vocabulary(&contents(&words));
            config.save_history = history_opt.is_active();
            config.run_in_background = background.is_active();
            config.recording_popup = popup.is_active();
            config.automatic_insertion = automatic_insertion.is_active();
            config.hold_shortcut = hold.text().trim().into();
            config.toggle_shortcut = toggle.text().trim().into();
            config.microphone = mic_for_save
                .active_id()
                .map(|s| s.to_string())
                .unwrap_or_default();
            config.setup_complete = true;
            if let Err(e) = config.validate() {
                status.set_text(&e.to_string());
                return;
            }
            let a = zeroize::Zeroizing::new(transcription_key.text().to_string());
            let b = zeroize::Zeroizing::new(cleanup_key.text().to_string());
            transcription_key.set_text("");
            cleanup_key.set_text("");
            let path = state.borrow().config_path.clone();
            let tx = tx.clone();
            save.set_sensitive(false);
            state.borrow_mut().saving = true;
            status.set_text("Saving… Unlock your desktop keyring if prompted.");
            std::thread::spawn(move || {
                let result = (|| {
                    credentials::save(&security::DesktopStore, &config, &a, &b)?;
                    config.save(&path)?;
                    Ok(Box::new(config))
                })();
                let _ = tx.send(Message::Saved(result));
            });
        }
    });
    delete_keys.connect_clicked({
        let state = state.clone();
        let status = status.clone();
        let tx = tx.clone();
        move |_| {
            if state.borrow().saving
                || state.borrow().in_flight
                || state.borrow().lifecycle.phase != Phase::Idle
            {
                status.set_text(
                    "Wait for dictation or credential work to finish before deleting keys.",
                );
                return;
            }
            let c = state.borrow().config.clone();
            state.borrow_mut().saving = true;
            status.set_text("Deleting provider keys… Unlock your desktop keyring if prompted.");
            let tx = tx.clone();
            std::thread::spawn(move || {
                let _ = tx.send(Message::KeysDeleted(credentials::delete(
                    &security::DesktopStore,
                    &c,
                )));
            });
        }
    });
    refresh_history.connect_clicked({
        let state = state.clone();
        let text = history_text.clone();
        move |_| {
            text.buffer().set_text(
                &state
                    .borrow()
                    .history
                    .entries
                    .iter()
                    .map(|e| format!("{} (Unix seconds)\n{}", e.timestamp, e.text))
                    .collect::<Vec<_>>()
                    .join("\n\n"),
            );
        }
    });
    clear_history.connect_clicked({
        let state = state.clone();
        let text = history_text.clone();
        let status = status.clone();
        let history_opt = history_opt.clone();
        move |_| {
            let mut s = state.borrow_mut();
            let empty = History::default();
            match empty.save(&s.history_path) {
                Ok(()) => {
                    s.history = empty;
                    history_opt.set_sensitive(true);
                    text.buffer().set_text("");
                    status.set_text(
                        "History cleared. Copies in backups or clipboard managers are unaffected.",
                    );
                }
                Err(e) => status.set_text(&e.to_string()),
            }
        }
    });
    let portal_stop = Rc::new(RefCell::new(None));
    let tray_stop = Rc::new(RefCell::new(Some(tray::start(
        {
            let tx = tx.clone();
            move |action| {
                let _ = tx.send(Message::Tray(action));
            }
        },
        {
            let tx = tx.clone();
            move |ready| {
                let _ = tx.send(Message::TrayAvailable(ready));
            }
        },
    ))));
    let background_hold = Rc::new(RefCell::new(config.run_in_background.then(|| app.hold())));
    let quit = gtk::gio::SimpleAction::new("quit", None);
    let cleanup: Rc<dyn Fn()> = Rc::new({
        let state = state.clone();
        let portal_stop = portal_stop.clone();
        let tray_stop = tray_stop.clone();
        let hold = background_hold.clone();
        let app = app.downgrade();
        move || {
            let mut s = state.borrow_mut();
            s.recorder = None;
            s.ticket = None;
            s.lifecycle.cancel();
            if let Some(cancelled) = &s.cancelled {
                cancelled.store(true, Ordering::Release);
            }
            if let Some(insertion) = s.insertion.take() {
                insertion.stop();
            }
            if let Some(stop) = portal_stop.borrow_mut().take() {
                let _ = tokio::sync::oneshot::Sender::send(stop, ());
            }
            if let Some(stop) = tray_stop.borrow_mut().take() {
                let _ = stop.send(());
            }
            hold.borrow_mut().take();
            if let Some(app) = app.upgrade() {
                app.withdraw_notification("dictation");
                app.withdraw_notification("background");
            }
        }
    });
    quit.connect_activate({
        let cleanup = cleanup.clone();
        let app = app.downgrade();
        move |_, _| {
            cleanup();
            if let Some(app) = app.upgrade() {
                for window in app.windows() {
                    window.destroy();
                }
                app.quit();
            }
        }
    });
    app.add_action(&quit);
    app.connect_shutdown(move |_| cleanup());
    shortcut_button.connect_clicked({
        let state = state.clone();
        let tx = tx.clone();
        let portal_stop = portal_stop.clone();
        let shortcut_status = shortcut_status.clone();
        let record = record.clone();
        let status = status.clone();
        let app = app.clone();
        move |button| {
            state.borrow_mut().portal_generation += 1;
            let portal_generation = state.borrow().portal_generation;
            if let Some(stop) = portal_stop.borrow_mut().take() {
                let _: std::result::Result<(), _> = tokio::sync::oneshot::Sender::send(stop, ());
                button.set_label("Enable global shortcuts…");
                shortcut_status.set_text("Global shortcuts disabled.");
                let mut s = state.borrow_mut();
                s.shortcuts.disconnect();
                s.shortcut_bindings = None;
                if s.lifecycle.phase == Phase::Recording {
                    s.recorder = None;
                    s.ticket = None;
                    s.lifecycle.cancel();
                    app.withdraw_notification("dictation");
                    record.set_label("Record");
                    status.set_text("Recording cancelled when global shortcuts were disabled.");
                }
                return;
            }
            let config = state.borrow().config.clone();
            let tx = tx.clone();
            *portal_stop.borrow_mut() = Some(portal::start(
                config.hold_shortcut,
                config.toggle_shortcut,
                move |notice| {
                    let _ = tx.send(Message::Shortcut(portal_generation, notice));
                },
            ));
            button.set_label("Disable global shortcuts");
            shortcut_status.set_text("Requesting desktop shortcut permission…");
        }
    });
    window.connect_close_request({
        let state = state.clone();
        let app = app.downgrade();
        move |window| {
            if state.borrow().config.run_in_background {
                window.set_visible(false);
                if let Some(app) = app.upgrade() {
                    let n = gtk::gio::Notification::new("Notype is running in the background");
                    n.set_body(Some("Use your enabled shortcut to dictate. Reopen Notype from the launcher or indicator."));
                    n.set_default_action("app.show-result");
                    n.add_button("Quit Notype", "app.quit");
                    app.send_notification(Some("background"), &n);
                }
            } else if let Some(app) = app.upgrade() { app.activate_action("quit", None); }
            glib::Propagation::Stop
        }
    });
    let weak_window = window.downgrade();
    glib::timeout_add_local(Duration::from_millis(50), {
        let state = state.clone();
        let app = app.clone();
        move || {
            if weak_window.upgrade().is_none() {
                return glib::ControlFlow::Break;
            }
            while let Ok(message) = rx.try_recv() {
                match message {
                    Message::Tray(action) => app.activate_action(match action { tray::Action::Open => "show-result", tray::Action::Toggle => "toggle-recording", tray::Action::Cancel => "cancel-recording", tray::Action::Quit => "quit" }, None),
                    Message::TrayAvailable(available) => tray_status.set_text(if available { "Desktop indicator connected: Open, Start/stop, Cancel and Quit." } else { "No compatible desktop indicator. Reopen the hidden window from your application launcher; use Quit to exit." }),
                    Message::Devices(result) => {
                        refresh.set_sensitive(true);
                        match result {
                            Ok(names) => {
                                let selected =
                                    mic.active_id().map(|s| s.to_string()).unwrap_or_default();
                                mic.remove_all();
                                mic.append(Some(""), "System default");
                                for name in &names {
                                    mic.append(Some(name), name);
                                }
                                if !selected.is_empty() && !names.contains(&selected) {
                                    mic.append(
                                        Some(&selected),
                                        &format!("Unavailable: {selected}"),
                                    );
                                }
                                mic.set_active_id(Some(&selected));
                            }
                            Err(e) => status.set_text(&e.to_string()),
                        }
                    }
                    Message::Processing(id) => {
                        let mut s = state.borrow_mut();
                        if s.lifecycle.accepts(id) && s.lifecycle.phase == Phase::Transcribing {
                            s.lifecycle.phase = Phase::Processing;
                            status.set_text("Refining text…");
                            if s.config.recording_popup { banner(&app, "Notype · Refining text", "Applying your cleanup preferences…", false); }
                        }
                    }
                    Message::Inserting(id) => {
                        let s = state.borrow();
                        if s.lifecycle.accepts(id) { status.set_text("Checking destination and inserting…"); }
                    }
                    Message::Done(id, result, delivery) => {
                        let mut s = state.borrow_mut();
                        s.in_flight = false;
                        s.cancelled = None;
                        record.set_sensitive(true);
                        if !s.lifecycle.finish(id) {
                            if matches!(delivery, Some(Delivery::Inserted | Delivery::Unconfirmed)) {
                                if let Ok(result) = &result {
                                    output.buffer().set_text(&result.text);
                                    raw_output.buffer().set_text(&result.raw);
                                    copy.set_sensitive(!result.text.is_empty());
                                }
                            }
                            status.set_text(if delivery == Some(Delivery::Inserted) { "Insertion finished before cancellation. Check the destination before repeating dictation." } else if delivery == Some(Delivery::Unconfirmed) { Delivery::Unconfirmed.message() } else { "Cancelled. Ready to record again. Existing results are retained." });
                            record.set_label("Record");
                            continue;
                        }
                        s.shortcuts.reset();
                        record.set_sensitive(true);
                        record.set_label("Record");
                        match result {
                            Ok(result) => {
                                output.buffer().set_text(&result.text);
                                raw_output.buffer().set_text(&result.raw);
                                copy.set_sensitive(!result.text.is_empty());
                                status.set_text(result.warning.as_deref().or(delivery.map(Delivery::message)).unwrap_or(
                                    if result.text.is_empty() {
                                        "No speech detected."
                                    } else {
                                        "Ready to copy. Nothing has been inserted."
                                    },
                                ));
                                if s.config.save_history
                                    && !result.text.is_empty()
                                    && result.warning.is_none()
                                {
                                    let path = s.history_path.clone();
                                    if s.history
                                        .append(&result.text)
                                        .and_then(|_| s.history.save(&path))
                                        .is_err()
                                    {
                                        status.set_text(
                                            "Result retained, but history could not be saved.",
                                        );
                                    }
                                }
                                if s.config.recording_popup { banner(&app, "Notype finished", if delivery == Some(Delivery::Inserted) { "Text inserted. A copy is retained in Notype." } else { "Open Notype to review the result and delivery status." }, false); }
                            }
                            Err(e) => { status.set_text(&e.to_string()); if s.config.recording_popup { banner(&app, "Notype · Dictation failed", "Open Notype for the error and recovery controls.", false); } },
                        }
                    }
                    Message::Saved(result) => {
                        save.set_sensitive(true);
                        state.borrow_mut().saving = false;
                        record.set_sensitive(!state.borrow().in_flight);
                        match result { Ok(c) => {
                            let mut s = state.borrow_mut();
                            if c.automatic_insertion && s.insertion.is_none() { s.insertion = Some(Integration::start()); }
                            if !c.automatic_insertion { if let Some(insertion) = s.insertion.take() { insertion.stop(); } }
                            if c.run_in_background && background_hold.borrow().is_none() { *background_hold.borrow_mut() = Some(app.hold()); }
                            if !c.run_in_background { background_hold.borrow_mut().take(); }
                            if !c.recording_popup { app.withdraw_notification("dictation"); }
                            s.config = *c;
                            status.set_text("Settings saved. Enable global shortcuts in Audio & shortcuts, then focus your destination field and dictate.");
                        }, Err(e) => status.set_text(&format!("{e} Settings were not applied; a key may already have been stored.")) }
                    }
                    Message::KeysDeleted(result) => {
                        state.borrow_mut().saving = false;
                        record.set_sensitive(!state.borrow().in_flight);
                        status.set_text(
                            &result
                                .map(|_| "Provider keys deleted.".to_owned())
                                .unwrap_or_else(|e| {
                                    format!("{e} Some keys may already have been deleted.")
                                }),
                        );
                    }
                    Message::Shortcut(id, _) if id != state.borrow().portal_generation => {}
                    Message::Shortcut(_, portal::Notice::Progress(stage)) => {
                        shortcut_status.set_text(stage.message())
                    }
                    Message::Shortcut(_, portal::Notice::Ready(bindings)) => {
                        let mut s = state.borrow_mut();
                        if s.shortcut_bindings
                            .as_ref()
                            .is_some_and(|old| old != &bindings)
                        {
                            s.shortcuts.disconnect();
                            if s.lifecycle.phase == Phase::Recording {
                                s.recorder = None;
                                s.ticket = None;
                                s.lifecycle.cancel();
                                app.withdraw_notification("dictation");
                                record.set_label("Record");
                                status.set_text("Recording cancelled because shortcut bindings changed. Use the new bindings to record again.");
                            }
                        }
                        shortcut_status.set_text(&format!(
                            "Hold: {} · Toggle: {}",
                            bindings.hold, bindings.toggle
                        ));
                        s.shortcut_bindings = Some(bindings);
                    }
                    Message::Shortcut(_, portal::Notice::Unavailable(failure)) => {
                        shortcut_status.set_text(failure.message());
                        portal_stop.borrow_mut().take();
                        shortcut_button.set_label("Enable global shortcuts…");
                        state.borrow_mut().shortcuts.disconnect();
                        state.borrow_mut().shortcut_bindings = None;
                        if state.borrow().lifecycle.phase == Phase::Recording {
                            state.borrow_mut().recorder = None;
                            state.borrow_mut().ticket = None;
                            state.borrow_mut().lifecycle.cancel();
                            app.withdraw_notification("dictation");
                            record.set_label("Record");
                            status.set_text(
                                "Recording cancelled because the shortcut session ended.",
                            );
                        }
                    }
                    Message::Shortcut(_, portal::Notice::Event(event)) => {
                        let mut s = state.borrow_mut();
                        let busy =
                            matches!(s.lifecycle.phase, Phase::Transcribing | Phase::Processing)
                                || s.in_flight
                                || s.saving;
                        let action = s.shortcuts.event(event, busy);
                        let phase = s.lifecycle.phase;
                        drop(s);
                        if matches!(
                            (action, phase),
                            (Some(Action::Start), Phase::Idle)
                                | (Some(Action::Stop), Phase::Recording)
                        ) {
                            on_record();
                        }
                    }
                }
            }
            {
                let mut s = state.borrow_mut();
                let availability = match &s.insertion { None => "Automatic insertion is off.", Some(i) if i.ready() => "Accessibility insertion is connected. Focus a supported field before using your shortcut.", Some(_) => "Accessibility insertion is unavailable or connecting. If it stays unavailable, disable and re-enable it in Settings. Copy remains available." };
                if insertion_status.text() != availability {
                    insertion_status.set_text(availability);
                }
                if !s.capture_ready && s.recorder.as_ref().is_some_and(|r| r.ready()) {
                    s.capture_ready = true;
                    s.started = Instant::now();
                    s.watchdog = Watchdog::default();
                    status.set_text("Recording… Stop to send audio to your configured provider.");
                    if s.config.recording_popup {
                        banner(
                            &app,
                            "Notype · Recording",
                            "Speak now. Release your hold shortcut or use Stop & transcribe.",
                            true,
                        );
                    }
                }
            }
            let fault = {
                let mut s = state.borrow_mut();
                if let Some(recorder) = s.recorder.as_ref() {
                    let frames = recorder.frames();
                    let failed = recorder.failed();
                    let elapsed = s.started.elapsed();
                    failed || s.watchdog.stalled(elapsed, frames)
                } else {
                    false
                }
            };
            if fault {
                let mut s = state.borrow_mut();
                s.recorder = None;
                s.ticket = None;
                s.lifecycle.cancel();
                s.shortcuts.reset();
                record.set_label("Record");
                status.set_text("Microphone disconnected or capture failed. Reconnect and retry.");
                if s.config.recording_popup {
                    banner(
                        &app,
                        "Notype · Microphone unavailable",
                        "Recording stopped. Open Notype to check audio settings.",
                        false,
                    );
                }
            }
            let full = state.borrow().recorder.as_ref().is_some_and(|r| r.full());
            if full
                || (state.borrow().lifecycle.phase == Phase::Recording
                    && state.borrow().started.elapsed() >= Duration::from_secs(120))
            {
                on_record();
            }
            glib::ControlFlow::Continue
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;
    struct Notifications(mpsc::Sender<Vec<String>>);
    #[zbus::interface(name = "org.freedesktop.Notifications")]
    impl Notifications {
        fn get_capabilities(&self) -> Vec<String> {
            vec!["actions".into(), "body".into()]
        }
        fn get_server_information(&self) -> (&str, &str, &str, &str) {
            ("Synthetic notifications", "Notype tests", "1", "1.2")
        }
        #[allow(clippy::too_many_arguments)]
        fn notify(
            &self,
            _app: &str,
            _replaces: u32,
            _icon: &str,
            _summary: &str,
            _body: &str,
            actions: Vec<String>,
            _hints: std::collections::HashMap<String, zbus::wire::OwnedVariant>,
            _timeout: i32,
        ) -> u32 {
            let _ = self.0.send(actions);
            1
        }
        fn close_notification(&self, _id: u32) {}
    }
    fn descendants(widget: &gtk::Widget, out: &mut Vec<gtk::Widget>) {
        out.push(widget.clone());
        let mut child = widget.first_child();
        while let Some(current) = child {
            descendants(&current, out);
            child = current.next_sibling();
        }
    }
    fn pump() {
        let context = glib::MainContext::default();
        for _ in 0..30 {
            while context.pending() {
                context.iteration(false);
            }
            std::thread::sleep(Duration::from_millis(10));
        }
    }
    #[test]
    #[ignore = "Run only in isolated Xvfb and D-Bus with NOTYPE_UI_TEST=1"]
    fn native_setup_clipboard_history_and_shutdown() {
        assert_eq!(std::env::var("NOTYPE_UI_TEST").as_deref(), Ok("1"));
        let (ready, ready_rx) = mpsc::channel();
        let (notify, notifications) = mpsc::channel();
        let (stop, stopped) = tokio::sync::oneshot::channel::<()>();
        let notification_thread = std::thread::spawn(move || {
            tokio::runtime::Builder::new_current_thread()
                .enable_all()
                .build()
                .unwrap()
                .block_on(async {
                    let connection = zbus::connection::Builder::session()
                        .name("org.freedesktop.Notifications")
                        .serve_at("/org/freedesktop/Notifications", Notifications(notify))
                        .build()
                        .await
                        .unwrap();
                    ready.send(()).unwrap();
                    let _ = stopped.await;
                    let _ = connection.close().await;
                });
        });
        ready_rx.recv_timeout(Duration::from_secs(5)).unwrap();
        let root = tempfile::tempdir().unwrap();
        std::env::set_var("XDG_CONFIG_HOME", root.path().join("config"));
        std::env::set_var("XDG_DATA_HOME", root.path().join("data"));
        let backend = std::env::var("GDK_BACKEND").unwrap();
        if backend == "x11" {
            assert!(std::env::var_os("WAYLAND_DISPLAY").is_none());
        } else {
            assert_eq!(backend, "wayland");
            assert_eq!(
                std::env::var("WAYLAND_DISPLAY").as_deref(),
                Ok("notype-test")
            );
            assert!(std::env::var_os("DISPLAY").is_none());
        }
        gtk::init().unwrap();
        assert!(gtk::gdk::Display::default()
            .unwrap()
            .type_()
            .name()
            .to_lowercase()
            .contains(&backend));
        let app = gtk::Application::builder()
            .application_id("so.notype.linux.test")
            .flags(gtk::gio::ApplicationFlags::NON_UNIQUE)
            .build();
        app.register(None::<&gtk::gio::Cancellable>).unwrap();
        let history_path = root.path().join("data/notype/history.json");
        notype_linux::config::atomic_save(&history_path, b"synthetic invalid history").unwrap();
        build(&app);
        pump();
        let window = app.active_window().unwrap();
        let mut widgets = Vec::new();
        descendants(window.upcast_ref(), &mut widgets);
        let button = |name: &str| {
            widgets
                .iter()
                .filter_map(|w| w.clone().downcast::<gtk::Button>().ok())
                .find(|b| b.label().as_deref() == Some(name))
                .unwrap()
        };
        let history_opt = widgets
            .iter()
            .filter_map(|w| w.clone().downcast::<gtk::CheckButton>().ok())
            .find(|w| {
                w.label().as_deref()
                    == Some("Save final text locally (up to 100 results; no audio)")
            })
            .unwrap();
        assert!(!history_opt.is_sensitive());
        assert_eq!(
            std::fs::read(&history_path).unwrap(),
            b"synthetic invalid history"
        );
        assert!(!root.path().join("config/notype/settings.json").exists());
        button("Save settings and credentials").emit_clicked();
        // Cancelling while a settings worker is outstanding must not leave the
        // Record control disabled after the worker finishes.
        button("Cancel").emit_clicked();
        pump();
        let settings = Config::load(&root.path().join("config/notype/settings.json")).unwrap();
        assert!(settings.setup_complete);
        assert!(!settings.save_history);
        assert!(button("Record").is_sensitive());
        assert!(settings.run_in_background && settings.recording_popup);
        assert!(!settings.automatic_insertion);
        banner(&app, "Synthetic recording", "Synthetic status", true);
        pump();
        let actions = notifications.recv_timeout(Duration::from_secs(2)).unwrap();
        assert!(actions.iter().any(|a| a == "Stop & transcribe"));
        assert!(actions.iter().any(|a| a == "Cancel"));
        // A stale notification action must not start a new recording.
        app.activate_action("stop-recording", None);
        assert_eq!(button("Record").label().as_deref(), Some("Record"));
        let output = widgets
            .iter()
            .filter_map(|w| w.clone().downcast::<gtk::TextView>().ok())
            .find(|w| !w.is_editable())
            .unwrap();
        output.buffer().set_text("Synthetic UI result");
        button("Copy result / Copy again").emit_clicked();
        let text = glib::MainContext::default()
            .block_on(
                gtk::gdk::Display::default()
                    .unwrap()
                    .clipboard()
                    .read_text_future(),
            )
            .unwrap();
        assert_eq!(text.as_deref(), Some("Synthetic UI result"));
        app.activate_action("show-result", None);
        pump();
        button("Clear all history").emit_clicked();
        assert!(history_opt.is_sensitive());
        assert!(History::load(&root.path().join("data/notype/history.json"))
            .unwrap()
            .entries
            .is_empty());
        window.close();
        pump();
        assert!(!window.is_visible());
        assert_eq!(app.windows().len(), 1);
        app.activate_action("show-result", None);
        pump();
        assert!(window.is_visible());
        app.activate_action("quit", None);
        pump();
        assert!(app.windows().is_empty());
        let _ = stop.send(());
        notification_thread.join().unwrap();
    }
}

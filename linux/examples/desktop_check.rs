//! Explicit, bounded manual diagnostics. Never loads settings, credentials or
//! providers, and never writes audio. Run only with the desktop user's consent.
use notype_linux::{capture::Capture, portal, shortcuts::Event};
use std::{
    sync::mpsc,
    time::{Duration, Instant},
};

fn microphone() -> Result<(), &'static str> {
    let capture = Capture::start("").map_err(|_| "Microphone worker could not start.")?;
    let deadline = Instant::now() + Duration::from_secs(10);
    while !capture.ready() {
        if capture.failed() || Instant::now() >= deadline {
            return Err("Default microphone did not become ready.");
        }
        std::thread::sleep(Duration::from_millis(20));
    }
    println!("Microphone ready; checking frame delivery for three seconds.");
    let before = capture.frames();
    std::thread::sleep(Duration::from_secs(3));
    let frames = capture.frames().saturating_sub(before);
    let failed = capture.failed();
    // Drop cancels capture without WAV encoding, persistence, or network access.
    drop(capture);
    if failed || frames == 0 {
        return Err("Microphone stopped or delivered no frames.");
    }
    println!("PASS: microphone delivered {frames} frames; audio discarded.");
    Ok(())
}

fn shortcuts(require_key_events: bool) -> Result<(), &'static str> {
    let (send, receive) = mpsc::channel();
    let runtime = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
        .map_err(|_| "Runtime initialization failed.")?;
    let (stop, cancelled) = tokio::sync::oneshot::channel();
    let worker = std::thread::spawn(move || {
        runtime.block_on(portal::run(
            "CTRL+ALT+space",
            "CTRL+ALT+SHIFT+space",
            cancelled,
            move |notice| {
                let _ = send.send(notice);
            },
            portal::Timeouts {
                approval: Duration::from_secs(240),
                ..portal::Timeouts::default()
            },
        ));
    });
    println!("Requesting shortcut approval. No microphone is opened by this check.");
    let mut deadline = Instant::now() + Duration::from_secs(300);
    let mut approved = None;
    let mut hold = false;
    let mut hold_complete = false;
    let mut toggle = false;
    let mut toggles_complete = 0;
    let result = loop {
        if Instant::now() >= deadline {
            break Err("Shortcut activation check timed out.");
        }
        match receive.recv_timeout(Duration::from_millis(100)) {
            Ok(portal::Notice::Progress(stage)) => println!("{}", stage.message()),
            Ok(portal::Notice::Ready(bindings)) => {
                if !require_key_events {
                    break Ok(());
                }
                if approved.as_ref() != Some(&bindings) {
                    deadline = Instant::now() + Duration::from_secs(180);
                    println!(
                        "Shortcuts approved. Hold: {}. Toggle: {}.",
                        bindings.hold, bindings.toggle
                    );
                    println!("Hold/release once, then press/release toggle twice. Use these actual desktop bindings.");
                    hold = false;
                    toggle = false;
                    hold_complete = false;
                    toggles_complete = 0;
                    approved = Some(bindings);
                }
            }
            Ok(portal::Notice::Unavailable(failure)) => {
                eprintln!("{}", failure.message());
                break Err("The real desktop shortcut check did not pass.");
            }
            Ok(portal::Notice::Event(event)) => {
                match event {
                    Event::HoldDown => {
                        hold = true;
                        println!("Hold press received.");
                    }
                    Event::HoldUp if hold => {
                        hold = false;
                        hold_complete = true;
                        println!("Hold press/release received.");
                    }
                    Event::ToggleDown => {
                        toggle = true;
                        println!("Toggle press received.");
                    }
                    Event::ToggleUp if toggle => {
                        toggle = false;
                        toggles_complete += 1;
                        println!("Toggle press/release received.");
                    }
                    _ => {}
                }
                if hold_complete && toggles_complete >= 2 {
                    break Ok(());
                }
            }
            Err(mpsc::RecvTimeoutError::Timeout) => {}
            Err(mpsc::RecvTimeoutError::Disconnected) => {
                break Err("Shortcut worker stopped unexpectedly.");
            }
        }
    };
    let _ = stop.send(());
    worker.join().map_err(|_| "Shortcut worker failed.")?;
    result?;
    if require_key_events {
        println!("PASS: hold/release and two toggle cycles; shortcut session closed.");
    } else {
        println!("PASS: desktop accepted both bindings; session closed. Physical key delivery was not tested.");
    }
    Ok(())
}

fn main() -> std::process::ExitCode {
    let result = match std::env::args().nth(1).as_deref() {
        Some("--microphone") => microphone(),
        Some("--shortcuts") => shortcuts(true),
        Some("--shortcut-registration") => shortcuts(false),
        _ => Err("Usage: desktop_check --microphone | --shortcuts | --shortcut-registration (explicit consent required)"),
    };
    match result {
        Ok(()) => std::process::ExitCode::SUCCESS,
        Err(message) => {
            eprintln!("{message}");
            std::process::ExitCode::FAILURE
        }
    }
}

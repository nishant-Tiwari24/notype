use notype_linux::{
    config::Config,
    pipeline,
    provider::{HttpProvider, Provider},
    recording,
};
use std::{
    io::{Read, Write},
    net::{TcpListener, TcpStream},
    thread,
    time::Duration,
};
fn request(stream: &mut TcpStream) -> Vec<u8> {
    stream
        .set_read_timeout(Some(Duration::from_secs(3)))
        .unwrap();
    let mut data = Vec::new();
    let mut buf = [0; 4096];
    loop {
        let n = stream.read(&mut buf).unwrap();
        assert!(n > 0);
        data.extend_from_slice(&buf[..n]);
        if let Some(end) = data.windows(4).position(|w| w == b"\r\n\r\n") {
            let header = String::from_utf8_lossy(&data[..end]).to_lowercase();
            let length: usize = header
                .lines()
                .find_map(|l| l.strip_prefix("content-length: "))
                .unwrap()
                .parse()
                .unwrap();
            if data.len() >= end + 4 + length {
                return data;
            }
        }
    }
}
fn respond(stream: &mut TcpStream, status: &str, body: &str, extra: &str) {
    write!(stream, "HTTP/1.1 {status}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n{extra}\r\n{body}",body.len()).unwrap();
}
#[test]
fn synthetic_audio_runs_through_multipart_and_cleanup() {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let base = format!("http://{}/v1", listener.local_addr().unwrap());
    let server = thread::spawn(move || {
        let (mut stream, _) = listener.accept().unwrap();
        let bytes = request(&mut stream);
        let wire = String::from_utf8_lossy(&bytes);
        assert!(wire.starts_with("POST /v1/audio/transcriptions "));
        assert!(wire.contains("name=\"model\""));
        assert!(wire.contains("whisper-large-v3"));
        assert!(wire.contains("verbose_json"));
        assert!(wire.contains("filename=\"dictation.wav\""));
        assert!(wire.contains("Bearer synthetic-key"));
        assert!(bytes.windows(4).any(|w| w == b"RIFF"));
        respond(
            &mut stream,
            "200 OK",
            r#"{"text":"synthetic sentence"}"#,
            "",
        );
        let (mut stream, _) = listener.accept().unwrap();
        let bytes = request(&mut stream);
        let wire = String::from_utf8_lossy(&bytes);
        assert!(wire.starts_with("POST /v1/chat/completions "));
        assert!(wire.contains("RAW_TRANSCRIPTION"));
        respond(
            &mut stream,
            "200 OK",
            r#"{"choices":[{"message":{"content":"Synthetic sentence."}}]}"#,
            "",
        );
    });
    let c = Config {
        transcription_url: base.clone(),
        cleanup_url: base,
        ..Config::default()
    };
    let p = HttpProvider::new(c.clone(), "synthetic-key".into(), "synthetic-key".into()).unwrap();
    let wav = recording::wav(&[100; 1600], 16000).unwrap();
    let r = pipeline::run(&p, &c, wav, None, "", || {}).unwrap();
    assert_eq!(r.text, "Synthetic sentence.");
    assert!(r.warning.is_none());
    server.join().unwrap();
}
#[test]
fn redirects_and_provider_bodies_are_not_followed_or_exposed() {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let base = format!("http://{}", listener.local_addr().unwrap());
    let server = thread::spawn(move || {
        let (mut s, _) = listener.accept().unwrap();
        request(&mut s);
        respond(
            &mut s,
            "302 Found",
            "synthetic secret body",
            "Location: https://example.com/never-follow\r\n",
        );
    });
    let p = HttpProvider::new(
        Config {
            transcription_url: base,
            ..Config::default()
        },
        "synthetic".into(),
        String::new(),
    )
    .unwrap();
    let error = p.transcribe(vec![0]).unwrap_err().to_string();
    assert!(error.contains("302"));
    assert!(!error.contains("secret"));
    server.join().unwrap();
}
#[test]
fn malformed_success_is_rejected() {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let base = format!("http://{}", listener.local_addr().unwrap());
    let server = thread::spawn(move || {
        let (mut s, _) = listener.accept().unwrap();
        request(&mut s);
        respond(&mut s, "200 OK", r#"{"unexpected":"synthetic"}"#, "");
    });
    let p = HttpProvider::new(
        Config {
            transcription_url: base,
            ..Config::default()
        },
        String::new(),
        String::new(),
    )
    .unwrap();
    assert!(p.transcribe(vec![0]).is_err());
    server.join().unwrap();
}

#[test]
fn timeout_is_bounded_and_the_next_request_can_recover() {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let base = format!("http://{}", listener.local_addr().unwrap());
    let server = thread::spawn(move || {
        let (mut slow, _) = listener.accept().unwrap();
        request(&mut slow);
        let (mut recovery, _) = listener.accept().unwrap();
        request(&mut recovery);
        respond(
            &mut recovery,
            "200 OK",
            r#"{"text":"Synthetic recovery"}"#,
            "",
        );
    });
    let provider = HttpProvider::new(
        Config {
            transcription_url: base,
            timeout_seconds: 1,
            ..Config::default()
        },
        String::new(),
        String::new(),
    )
    .unwrap();
    let started = std::time::Instant::now();
    assert!(matches!(
        provider.transcribe(vec![0]),
        Err(notype_linux::Error::Network)
    ));
    assert!(started.elapsed() < Duration::from_secs(4));
    assert_eq!(provider.transcribe(vec![0]).unwrap(), "Synthetic recovery");
    server.join().unwrap();
}

#[test]
fn oversized_response_is_rejected_before_json_parsing() {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let base = format!("http://{}", listener.local_addr().unwrap());
    let server = thread::spawn(move || {
        let (mut stream, _) = listener.accept().unwrap();
        request(&mut stream);
        let body = format!("{{\"text\":\"Synthetic\"}}{}", " ".repeat(1_048_576));
        // The client may close as soon as its bounded read is full.
        let _ = write!(
            stream,
            "HTTP/1.1 200 OK\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
            body.len()
        );
    });
    let provider = HttpProvider::new(
        Config {
            transcription_url: base,
            ..Config::default()
        },
        String::new(),
        String::new(),
    )
    .unwrap();
    assert!(matches!(
        provider.transcribe(vec![0]),
        Err(notype_linux::Error::Response)
    ));
    server.join().unwrap();
}

use crate::{config::Config, provider::Provider, Error, Result};
use std::sync::atomic::{AtomicBool, Ordering};
pub struct Outcome {
    pub raw: String,
    pub text: String,
    pub warning: Option<String>,
}
pub fn run(
    provider: &impl Provider,
    config: &Config,
    audio: Vec<u8>,
    selected: Option<&str>,
    context: &str,
    processing: impl FnOnce(),
) -> Result<Outcome> {
    run_cancellable(
        provider,
        config,
        audio,
        selected,
        context,
        processing,
        &AtomicBool::new(false),
    )
}

pub fn run_cancellable(
    provider: &impl Provider,
    config: &Config,
    audio: Vec<u8>,
    selected: Option<&str>,
    context: &str,
    processing: impl FnOnce(),
    cancelled: &AtomicBool,
) -> Result<Outcome> {
    let check = || {
        if cancelled.load(Ordering::Acquire) {
            Err(Error::Cancelled)
        } else {
            Ok(())
        }
    };
    check()?;
    let raw = provider.transcribe(audio)?;
    check()?;
    if raw.is_empty()
        || (config.exact_wording && config.output_language.is_empty() && selected.is_none())
    {
        return Ok(Outcome {
            text: raw.clone(),
            raw,
            warning: None,
        });
    }
    processing();
    check()?;
    let processed = provider.process(&raw, selected, context);
    check()?;
    match processed {
        Ok(text)
            if text != "EMPTY"
                && !suspicious(
                    &raw,
                    &text,
                    selected.is_some() || !config.output_language.is_empty(),
                ) =>
        {
            Ok(Outcome {
                raw,
                text,
                warning: None,
            })
        }
        Ok(text)
            if text == "EMPTY" && raw.split_whitespace().count() <= 4 && selected.is_none() =>
        {
            Ok(Outcome {
                raw,
                text: String::new(),
                warning: None,
            })
        }
        result => {
            let warning = match result {
                Err(e) => e.to_string(),
                _ => "Cleanup output failed validation.".into(),
            };
            // Failed editing must never turn a spoken command into replacement text.
            let text = selected.unwrap_or(&raw).to_owned();
            Ok(Outcome {
                raw,
                text,
                warning: Some(format!(
                    "{warning} Original text retained; nothing was inserted."
                )),
            })
        }
    }
}
fn suspicious(raw: &str, text: &str, skip: bool) -> bool {
    if skip {
        return false;
    }
    use std::collections::HashSet;
    let raw = raw.to_lowercase();
    let text = text.to_lowercase();
    if text.contains("raw_transcription") || text.contains("hard contract:") {
        return true;
    }
    let stop: HashSet<_> = "a an and are as at be but by can could for from had has have he her him his i if in into is it its just me my of on or our please she so that the their them then there this to um uh was we were what when where who with would you your".split_whitespace().collect();
    let tokens = |s: &str| -> HashSet<String> {
        s.split(|c: char| !c.is_alphanumeric())
            .filter(|s| s.chars().count() > 1 && !stop.contains(s))
            .map(str::to_owned)
            .collect()
    };
    let raw_tokens = tokens(&raw);
    let clean_tokens = tokens(&text);
    if raw_tokens.is_empty() || clean_tokens.is_empty() {
        return false;
    }
    let markers: HashSet<String> = "ask answer compose create draft email generate make message prompt reply respond response summarize tell translate write claude chatgpt ai llm".split_whitespace().map(str::to_owned).collect();
    let raw_markers: HashSet<_> = raw_tokens.intersection(&markers).collect();
    if raw_markers.is_empty() {
        return false;
    }
    let preamble = |s: &str| {
        [
            "sure",
            "certainly",
            "here is",
            "here's",
            "i can",
            "i'd be happy to",
            "i would be happy to",
            "absolutely",
        ]
        .iter()
        .any(|p| {
            s.strip_prefix(p)
                .is_some_and(|rest| rest.chars().next().is_none_or(|c| !c.is_alphanumeric()))
        })
    };
    (preamble(&text) && !preamble(&raw))
        || (!raw_markers.iter().any(|s| clean_tokens.contains(*s))
            && (raw_tokens.intersection(&clean_tokens).count() as f64 / raw_tokens.len() as f64)
                < 0.35)
}

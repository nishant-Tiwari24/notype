//! Live dictation chunking.
//!
//! While a live recording runs, the app drains the microphone buffer and
//! feeds it here. The chunker cuts the audio at short pauses (or at a
//! length cap) and returns one chunk at a time, so each chunk can be
//! transcribed and pasted while the user keeps speaking. Pure logic; the
//! app does the audio, network and paste work.

/// Shortest chunk that can be cut.
const MIN_SECS: f32 = 2.0;
/// Longest chunk before a forced cut (keeps latency low).
const MAX_SECS: f32 = 6.0;
/// Window size used to measure the level of a pause.
const WINDOW_SECS: f32 = 0.05;
/// Peak level (i16 scale) at or below which a window counts as a pause.
const QUIET_LEVEL: i32 = 350;
/// How much audio before the end is searched for a pause.
const TAIL_SECS: f32 = 1.5;

pub struct Chunker {
    rate: u32,
    pending: Vec<i16>,
}

impl Chunker {
    pub fn new(rate: u32) -> Self {
        Self {
            rate,
            pending: Vec::new(),
        }
    }

    pub fn push(&mut self, samples: &[i16]) {
        self.pending.extend_from_slice(samples);
    }

    pub fn pending_len(&self) -> usize {
        self.pending.len()
    }

    /// Return the next chunk when a pause or the length cap allows it.
    pub fn take_chunk(&mut self) -> Option<Vec<i16>> {
        if self.rate == 0 {
            return None;
        }
        let rate = self.rate as usize;
        let min = (rate as f32 * MIN_SECS) as usize;
        let max = (rate as f32 * MAX_SECS) as usize;
        if self.pending.len() < min {
            return None;
        }
        let cut = if self.pending.len() >= max {
            // Cut at the last pause near the cap, else exactly at the cap.
            self.find_pause(max * 7 / 8, max).unwrap_or(max)
        } else {
            self.find_pause(min, self.pending.len())?
        };
        Some(self.pending.drain(..cut).collect())
    }

    /// Take all buffered audio, even when it is shorter than one chunk.
    /// Used to flush the last words when live dictation stops.
    pub fn take_all(&mut self) -> Vec<i16> {
        std::mem::take(&mut self.pending)
    }

    /// Start index of the quietest pause window in `[from, to)`, if that
    /// window is quiet enough to be a pause.
    fn find_pause(&self, from: usize, to: usize) -> Option<usize> {
        let rate = self.rate as usize;
        let win = ((rate as f32 * WINDOW_SECS) as usize).max(1);
        let tail = (rate as f32 * TAIL_SECS) as usize;
        let start = to.saturating_sub(tail).max(from);
        if to < start + win {
            return None;
        }
        let mut best: Option<(i32, usize)> = None;
        let mut i = start;
        while i + win <= to {
            let peak = self.pending[i..i + win]
                .iter()
                .map(|s| (*s as i32).abs())
                .max()
                .unwrap_or(0);
            if best.is_none_or(|(p, _)| peak < p) {
                best = Some((peak, i));
            }
            i += win;
        }
        match best {
            Some((peak, at)) if peak <= QUIET_LEVEL => Some(at.max(from)),
            _ => None,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const RATE: u32 = 8000;

    fn loud(secs: f32) -> Vec<i16> {
        vec![6000; (RATE as f32 * secs) as usize]
    }

    fn quiet(secs: f32) -> Vec<i16> {
        vec![0; (RATE as f32 * secs) as usize]
    }

    #[test]
    fn waits_for_minimum_length() {
        let mut c = Chunker::new(RATE);
        c.push(&loud(1.5));
        assert!(c.take_chunk().is_none());
        assert_eq!(c.pending_len(), (RATE as f32 * 1.5) as usize);
    }

    #[test]
    fn splits_at_a_pause() {
        let mut c = Chunker::new(RATE);
        // 2.2 s speech + 0.4 s pause + 1.0 s speech = 3.6 s.
        c.push(&loud(2.2));
        c.push(&quiet(0.4));
        c.push(&loud(1.0));
        let chunk = c.take_chunk().expect("pause after 2.2 s allows a cut");
        // The cut lands in the quiet region (between 2.2 s and 2.6 s).
        assert!(
            chunk.len() >= (RATE as f32 * MIN_SECS) as usize
                && chunk.len() <= (RATE as f32 * 2.6) as usize,
            "chunk length {} samples",
            chunk.len()
        );
        assert!(chunk.iter().any(|s| s.abs() > 100), "chunk keeps speech");
        // The rest is still pending and is not cut until more audio arrives.
        assert!(c.pending_len() as f32 >= RATE as f32 * 1.0);
    }

    #[test]
    fn does_not_split_in_the_middle_of_speech() {
        let mut c = Chunker::new(RATE);
        c.push(&loud(4.5));
        assert!(c.take_chunk().is_none());
    }

    #[test]
    fn forces_a_cut_at_the_cap() {
        let mut c = Chunker::new(RATE);
        c.push(&loud(8.0));
        let chunk = c.take_chunk().expect("cap reached");
        assert_eq!(chunk.len(), (RATE as f32 * MAX_SECS) as usize);
        assert_eq!(c.pending_len(), (RATE as f32 * 2.0) as usize);
    }

    #[test]
    fn zero_rate_never_cuts_or_panics() {
        let mut c = Chunker::new(0);
        c.push(&[1, 2, 3]);
        assert!(c.take_chunk().is_none());
    }
}

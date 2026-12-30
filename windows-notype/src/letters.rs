//! Saved letters for the Typewriter window: a small JSON store under the
//! Notype data folder, one file with up to 200 letters.

use crate::{config::atomic_save, Error, Result};
use serde::{Deserialize, Serialize};
use std::path::Path;

const MAX_LETTERS: usize = 200;
const MAX_TEXT_BYTES: usize = 200_000;

#[derive(Clone, Serialize, Deserialize)]
pub struct LetterStyle {
    pub paper: usize,
    pub ink: usize,
    pub ribbon: usize,
    pub margin: usize,
    pub scale: usize,
    pub stamp: usize,
    pub flower: usize,
    pub lamp: bool,
}

impl Default for LetterStyle {
    fn default() -> Self {
        Self {
            paper: 0,
            ink: 0,
            ribbon: 0,
            margin: 1,
            scale: 1,
            stamp: 0,
            flower: 0,
            lamp: false,
        }
    }
}

#[derive(Clone, Serialize, Deserialize)]
pub struct Letter {
    pub id: u64,
    pub created: u64,
    pub title: String,
    pub text: String,
    pub style: LetterStyle,
}

#[derive(Default, Serialize, Deserialize)]
pub struct Letters {
    pub items: Vec<Letter>,
}

impl Letters {
    pub fn load(path: &Path) -> Result<Self> {
        match std::fs::File::open(path) {
            Ok(file) => {
                let data = crate::config::read_bounded(file, 50_000_000)?;
                let mut letters: Self =
                    serde_json::from_slice(&data).map_err(|_| Error::Storage)?;
                letters.items.truncate(MAX_LETTERS);
                Ok(letters)
            }
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(Self::default()),
            Err(_) => Err(Error::Storage),
        }
    }

    pub fn save(&self, path: &Path) -> Result<()> {
        if self.items.len() > MAX_LETTERS {
            return Err(Error::Storage);
        }
        atomic_save(path, &serde_json::to_vec(self).map_err(|_| Error::Storage)?)
    }

    pub fn new_letter(&mut self, text: &str) -> u64 {
        let id = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap_or_default()
            .as_millis() as u64;
        let title = if text.trim().is_empty() {
            "Untitled letter".to_owned()
        } else {
            text.lines()
                .next()
                .unwrap_or("Untitled letter")
                .chars()
                .take(40)
                .collect()
        };
        self.items.insert(
            0,
            Letter {
                id,
                created: id / 1000,
                title,
                text: text.to_owned(),
                style: LetterStyle::default(),
            },
        );
        self.items.truncate(MAX_LETTERS);
        id
    }

    pub fn get(&self, id: u64) -> Option<&Letter> {
        self.items.iter().find(|l| l.id == id)
    }

    pub fn get_mut(&mut self, id: u64) -> Option<&mut Letter> {
        self.items.iter_mut().find(|l| l.id == id)
    }

    pub fn delete(&mut self, id: u64) {
        self.items.retain(|l| l.id != id);
    }
}

pub fn stamp_name(index: usize) -> &'static str {
    match index % 5 {
        0 => "None",
        1 => "Postmark",
        2 => "Seal",
        3 => "Stamp",
        _ => "Wax",
    }
}

pub fn flower_name(index: usize) -> &'static str {
    match index % 6 {
        0 => "None",
        1 => "Daisy",
        2 => "Rose",
        3 => "Tulip",
        4 => "Lily",
        _ => "Violet",
    }
}

pub fn ribbon_name(index: usize) -> &'static str {
    match index % 3 {
        0 => "Clean",
        1 => "Faded",
        _ => "Worn",
    }
}

pub fn margin_name(index: usize) -> &'static str {
    match index % 3 {
        0 => "Narrow",
        1 => "Printed",
        _ => "Wide",
    }
}

pub fn scale_name(index: usize) -> &'static str {
    match index % 3 {
        0 => "Small",
        1 => "Normal",
        _ => "Large",
    }
}

pub const PAPER_NAMES: [&str; 5] = ["Cream", "Ivory", "Grey", "Kraft", "Airmail"];
pub const INK_NAMES: [&str; 4] = ["Black", "Blue-black", "Brown", "Red"];

pub fn paper_color(index: usize) -> egui::Color32 {
    match index % 5 {
        0 => egui::Color32::from_rgb(0xEC, 0xE7, 0xDC),
        1 => egui::Color32::from_rgb(0xF5, 0xF2, 0xE8),
        2 => egui::Color32::from_rgb(0xDD, 0xDB, 0xD5),
        3 => egui::Color32::from_rgb(0xC7, 0xA8, 0x80),
        _ => egui::Color32::from_rgb(0xE0, 0xE8, 0xF0),
    }
}

pub fn ink_color(index: usize) -> egui::Color32 {
    match index % 4 {
        0 => egui::Color32::from_rgb(0x1E, 0x1C, 0x1A),
        1 => egui::Color32::from_rgb(0x1C, 0x26, 0x42),
        2 => egui::Color32::from_rgb(0x4A, 0x2E, 0x20),
        _ => egui::Color32::from_rgb(0x9C, 0x24, 0x1E),
    }
}

#[allow(unused)]
pub const _MAX_TEXT_BYTES: usize = MAX_TEXT_BYTES;

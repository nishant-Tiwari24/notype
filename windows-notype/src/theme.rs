/* note-label: NL-SWIFT-974E */
//! Notype for Windows design tokens (note-label v1).
//!
//! Replicated from the vendored macOS SwiftUI + web reference sources:
//! paper canvas (`onboarding.bg`), ink text, green brand accent
//! (`brand.notype`), plum, amber, blush and cream, hairline card borders,
//! hard offset elevation, and the bundled EB Garamond / Figtree / Special
//! Elite typefaces. Every screen reads from these constants; raw colors and
//! sizes belong here, not in `app.rs`.

use eframe::egui;

// ---------- Colors ----------

/// Paper canvas (`onboarding.bg`).
pub const BG_PANEL: egui::Color32 = egui::Color32::from_rgb(236, 231, 220);
/// Card surface: ink 4% over paper (`onboarding.card`).
pub const BG_CARD: egui::Color32 = egui::Color32::from_rgb(228, 223, 213);
/// Cream input and light surface (`brand.notypeCream`).
pub const BG_INPUT: egui::Color32 = egui::Color32::from_rgb(255, 255, 235);
/// Deeper paper panel (`onboarding.panel`): footer, hover and dividers.
pub const BG_SUBTLE: egui::Color32 = egui::Color32::from_rgb(226, 220, 207);

/// Deep green accent (`brand.notype`): header bar, primary actions, links.
pub const HEADER_BG: egui::Color32 = egui::Color32::from_rgb(3, 79, 70);
/// Cream text on the green accent (`brand.notypeCream`).
pub const HEADER_TEXT: egui::Color32 = egui::Color32::from_rgb(255, 255, 235);
/// Lighter green hover/active accent (`web --green-2`).
pub const ACCENT_HOVER: egui::Color32 = egui::Color32::from_rgb(11, 107, 94);

/// Primary ink text (`onboarding.ink`).
pub const TEXT_PRIMARY: egui::Color32 = egui::Color32::from_rgb(42, 40, 37);
/// Secondary helper text (`onboarding.soft` darkened 25% toward ink so
/// 12-13 px helper copy passes AA on card and panel surfaces).
pub const TEXT_MUTED: egui::Color32 = egui::Color32::from_rgb(91, 85, 75);
/// Recording indicator and error text (`brand.notypePlum`).
pub const DANGER_TEXT: egui::Color32 = egui::Color32::from_rgb(94, 34, 74);
/// Processing indicator text (same AA-safe soft ink as `TEXT_MUTED`).
pub const WORKING_TEXT: egui::Color32 = egui::Color32::from_rgb(91, 85, 75);

/// Card hairline border (`onboarding.line`: ink 14% over paper).
pub const BORDER_CARD: egui::Color32 = egui::Color32::from_rgb(209, 204, 194);
/// Input border, resting: ink 30% over the card surface.
pub const BORDER_INACTIVE: egui::Color32 = egui::Color32::from_rgb(172, 168, 160);
/// Input border, hovered: ink 50% over the card surface.
pub const BORDER_HOVER: egui::Color32 = egui::Color32::from_rgb(135, 131, 125);
/// Input border, focused: brand green accent.
pub const BORDER_ACTIVE: egui::Color32 = egui::Color32::from_rgb(3, 79, 70);

/// Selected text background (`brand.notypeBlush`).
pub const SELECTION_BG: egui::Color32 = egui::Color32::from_rgb(244, 220, 226);
/// Selected text outline (`brand.notypePlum`).
pub const SELECTION_STROKE: egui::Color32 = egui::Color32::from_rgb(94, 34, 74);

/// Privacy, disclaimer and status notice fill (`brand.notypeBlush`).
pub const INFO_BG: egui::Color32 = egui::Color32::from_rgb(244, 220, 226);
/// Privacy, disclaimer and status notice border: plum 25% over blush.
pub const INFO_BORDER: egui::Color32 = egui::Color32::from_rgb(207, 175, 189);
/// Privacy, disclaimer and status notice text (ink).
pub const INFO_TEXT: egui::Color32 = egui::Color32::from_rgb(42, 40, 37);
/// Amber highlight (`brand.notypeAmber`): pressed-control fill.
pub const AMBER: egui::Color32 = egui::Color32::from_rgb(240, 174, 57);

// ---------- Geometry ----------

/// Card corner radius (px), matching `onboardingCard(cornerRadius: 14)`.
pub const RADIUS_CARD: f32 = 14.0;
/// Input corner radius (px).
pub const RADIUS_INPUT: f32 = 6.0;
/// Button corner radius (px).
pub const RADIUS_BUTTON: f32 = 8.0;
/// Info box and status banner corner radius (px), matching settings cards.
pub const RADIUS_INFO: f32 = 10.0;
/// Header badge corner radius (px).
pub const RADIUS_BADGE: f32 = 4.0;

/// Standard border width (px).
pub const BORDER_WIDTH: f32 = 1.0;
/// Focused / selected border width (px).
pub const BORDER_WIDTH_FOCUS: f32 = 1.5;

/// Extra-small spacing step (px).
pub const SPACE_XS: f32 = 4.0;
/// Small spacing step (px).
pub const SPACE_SM: f32 = 6.0;
/// Medium spacing step (px).
pub const SPACE_MD: f32 = 8.0;
/// Large spacing step (px).
pub const SPACE_LG: f32 = 12.0;
/// Extra-large spacing step (px).
pub const SPACE_XL: f32 = 16.0;

/// Button horizontal padding (px).
pub const PAD_BUTTON_X: f32 = 16.0;
/// Button vertical padding (px).
pub const PAD_BUTTON_Y: f32 = 8.0;
/// Card inner padding (px), matching settings cards.
pub const PAD_CARD: f32 = 16.0;
/// Info box and status banner inner padding (px).
pub const PAD_INFO: f32 = 12.0;
/// Header badge horizontal padding (px).
pub const PAD_BADGE_X: f32 = 8.0;
/// Header badge vertical padding (px).
pub const PAD_BADGE_Y: f32 = 2.0;
/// Window content margin, all sides (px).
pub const WINDOW_MARGIN: f32 = 12.0;
/// Minimum interactive width (px).
pub const INTERACT_W: f32 = 32.0;
/// Minimum interactive height (px).
pub const INTERACT_H: f32 = 32.0;
/// Indent step (px).
pub const INDENT: f32 = 24.0;

/// Primary Record / Stop button width (px).
pub const RECORD_BTN_W: f32 = 140.0;
/// Action button height (px).
pub const RECORD_BTN_H: f32 = 36.0;
/// Language code field width (px).
pub const LANGUAGE_FIELD_W: f32 = 80.0;
/// Default window width (logical px), matching SetupWindowLayout.contentWidth.
pub const DEFAULT_WINDOW_W: f32 = 820.0;
/// Default window height (logical px), matching preferredContentHeight.
pub const DEFAULT_WINDOW_H: f32 = 680.0;
/// Minimum window width (logical px).
pub const MIN_WINDOW_W: f32 = 520.0;
/// Minimum window height (logical px).
pub const MIN_WINDOW_H: f32 = 480.0;

// ---------- Typography ----------

/// Header title size (px), EB Garamond.
pub const FONT_HEADING: f32 = 30.0;
/// Card section title size (px), EB Garamond.
pub const FONT_SECTION: f32 = 16.0;
/// Body text size (px), Figtree.
pub const FONT_BODY: f32 = 14.0;
/// Button label size (px), Figtree.
pub const FONT_BUTTON: f32 = 14.0;
/// Privacy, status banner and indicator text size (px), Figtree.
pub const FONT_INFO: f32 = 13.0;
/// System monospace size (px).
pub const FONT_MONO: f32 = 13.0;
/// Small text style size (px), Figtree.
pub const FONT_SMALL: f32 = 12.0;
/// Header badge text size (px), Special Elite typewriter.
pub const FONT_BADGE: f32 = 12.0;
/// Footer disclaimer text size (px), Figtree.
pub const FONT_FOOTER: f32 = 12.0;

// ---------- Elevation ----------

/// Hard offset elevation (`box-shadow: 0 2px 0 rgba(0,0,0,.18)`).
pub const CARD_SHADOW: egui::Shadow = egui::Shadow {
    offset: egui::vec2(0.0, 2.0),
    blur: 0.0,
    spread: 0.0,
    color: egui::Color32::from_black_alpha(46),
};

// ---------- Font families ----------

/// Serif heading family backed by the bundled EB Garamond TTFs.
pub fn serif() -> egui::FontFamily {
    egui::FontFamily::Name("serif".into())
}

/// Typewriter display family backed by bundled Special Elite.
pub fn typewriter() -> egui::FontFamily {
    egui::FontFamily::Name("typewriter".into())
}

// ---------- Frames ----------

/// Paper card with a crisp 1 px hairline border and hard offset shadow.
pub fn card_frame() -> egui::Frame {
    egui::Frame::none()
        .fill(BG_CARD)
        .stroke(egui::Stroke::new(BORDER_WIDTH, BORDER_CARD))
        .rounding(egui::Rounding::same(RADIUS_CARD))
        .inner_margin(egui::Margin::same(PAD_CARD))
        .outer_margin(egui::Margin::symmetric(0.0, SPACE_XS))
        .shadow(CARD_SHADOW)
}

/// Full-width green header bar.
pub fn header_frame() -> egui::Frame {
    egui::Frame::none()
        .fill(HEADER_BG)
        .inner_margin(egui::Margin::symmetric(SPACE_XL, SPACE_LG))
}

/// Cream pill for small typewriter text on the green header.
pub fn badge_frame() -> egui::Frame {
    egui::Frame::none()
        .fill(BG_INPUT)
        .rounding(egui::Rounding::same(RADIUS_BADGE))
        .inner_margin(egui::Margin::symmetric(PAD_BADGE_X, PAD_BADGE_Y))
}

/// Blush privacy / disclosure notice box.
pub fn info_frame() -> egui::Frame {
    egui::Frame::none()
        .fill(INFO_BG)
        .stroke(egui::Stroke::new(BORDER_WIDTH, INFO_BORDER))
        .rounding(egui::Rounding::same(RADIUS_INFO))
        .inner_margin(egui::Margin::same(PAD_INFO))
}

/// Status banner in the footer; wraps text and keeps the container border.
pub fn banner_frame() -> egui::Frame {
    egui::Frame::none()
        .fill(INFO_BG)
        .stroke(egui::Stroke::new(BORDER_WIDTH, INFO_BORDER))
        .rounding(egui::Rounding::same(RADIUS_INFO))
        .inner_margin(egui::Margin::same(PAD_INFO))
}

/// Fixed footer bar fill (the panel draws its own top separator).
pub fn footer_frame() -> egui::Frame {
    egui::Frame::none()
        .fill(BG_SUBTLE)
        .inner_margin(egui::Margin::symmetric(SPACE_LG, SPACE_MD))
}

/// Install the bundled Notype typefaces and the Windows visual style.
pub fn apply(ctx: &egui::Context) {
    // Bundled typefaces from the macOS app (OFL 1.1 / Apache 2.0).
    let mut fonts = egui::FontDefinitions::default();
    fonts.font_data.insert(
        "figtree".to_owned(),
        egui::FontData::from_static(include_bytes!("../resources/fonts/Figtree.ttf")),
    );
    fonts.font_data.insert(
        "ebgaramond".to_owned(),
        egui::FontData::from_static(include_bytes!("../resources/fonts/EBGaramond.ttf")),
    );
    fonts.font_data.insert(
        "ebgaramond-italic".to_owned(),
        egui::FontData::from_static(include_bytes!("../resources/fonts/EBGaramond-Italic.ttf")),
    );
    fonts.font_data.insert(
        "specialelite".to_owned(),
        egui::FontData::from_static(include_bytes!(
            "../resources/fonts/SpecialElite-Regular.ttf"
        )),
    );
    if let Some(proportional) = fonts.families.get_mut(&egui::FontFamily::Proportional) {
        proportional.insert(0, "figtree".to_owned());
        proportional.push("specialelite".to_owned());
    }
    fonts.families.insert(
        serif(),
        vec![
            "ebgaramond".to_owned(),
            "ebgaramond-italic".to_owned(),
            "figtree".to_owned(),
        ],
    );
    fonts.families.insert(
        typewriter(),
        vec!["specialelite".to_owned(), "figtree".to_owned()],
    );
    ctx.set_fonts(fonts);

    let mut style = (*ctx.style()).clone();
    let mut visuals = egui::Visuals::light();

    // Paper surfaces: canvas, cards, cream inputs and deeper panels.
    visuals.panel_fill = BG_PANEL;
    visuals.window_fill = BG_PANEL;
    visuals.faint_bg_color = BG_SUBTLE;
    visuals.extreme_bg_color = BG_INPUT;
    visuals.code_bg_color = BG_SUBTLE;
    visuals.window_stroke = egui::Stroke::new(BORDER_WIDTH, BORDER_CARD);
    visuals.window_rounding = egui::Rounding::same(RADIUS_CARD);
    visuals.menu_rounding = egui::Rounding::same(RADIUS_INPUT);
    visuals.hyperlink_color = ACCENT_HOVER;
    visuals.error_fg_color = DANGER_TEXT;
    visuals.warn_fg_color = WORKING_TEXT;
    visuals.button_frame = true;
    visuals.striped = false;

    // Selection: blush fill with a plum outline (ink text stays readable).
    visuals.selection.bg_fill = SELECTION_BG;
    visuals.selection.stroke = egui::Stroke::new(BORDER_WIDTH_FOCUS, SELECTION_STROKE);

    // Non-interactive: labels, separators, card outlines.
    visuals.widgets.noninteractive.bg_fill = BG_CARD;
    visuals.widgets.noninteractive.weak_bg_fill = BG_PANEL;
    visuals.widgets.noninteractive.bg_stroke = egui::Stroke::new(BORDER_WIDTH, BORDER_CARD);
    visuals.widgets.noninteractive.fg_stroke = egui::Stroke::new(BORDER_WIDTH, TEXT_PRIMARY);
    visuals.widgets.noninteractive.rounding = egui::Rounding::same(RADIUS_CARD);
    visuals.widgets.noninteractive.expansion = 0.0;

    // Resting controls: cream paper frame instead of the default gray OS button.
    visuals.widgets.inactive.bg_fill = BG_INPUT;
    visuals.widgets.inactive.weak_bg_fill = BG_INPUT;
    visuals.widgets.inactive.bg_stroke = egui::Stroke::new(BORDER_WIDTH, BORDER_INACTIVE);
    visuals.widgets.inactive.fg_stroke = egui::Stroke::new(BORDER_WIDTH, TEXT_PRIMARY);
    visuals.widgets.inactive.rounding = egui::Rounding::same(RADIUS_INPUT);
    visuals.widgets.inactive.expansion = 0.0;

    // Hovered controls: deeper paper fill, darker ink border.
    visuals.widgets.hovered.bg_fill = BG_SUBTLE;
    visuals.widgets.hovered.weak_bg_fill = BG_SUBTLE;
    visuals.widgets.hovered.bg_stroke = egui::Stroke::new(BORDER_WIDTH, BORDER_HOVER);
    visuals.widgets.hovered.fg_stroke = egui::Stroke::new(BORDER_WIDTH, TEXT_PRIMARY);
    visuals.widgets.hovered.rounding = egui::Rounding::same(RADIUS_INPUT);
    visuals.widgets.hovered.expansion = 0.0;

    // Pressed / focused controls: amber fill with a green focus ring.
    visuals.widgets.active.bg_fill = AMBER;
    visuals.widgets.active.weak_bg_fill = AMBER;
    visuals.widgets.active.bg_stroke = egui::Stroke::new(BORDER_WIDTH_FOCUS, BORDER_ACTIVE);
    visuals.widgets.active.fg_stroke = egui::Stroke::new(BORDER_WIDTH_FOCUS, TEXT_PRIMARY);
    visuals.widgets.active.rounding = egui::Rounding::same(RADIUS_INPUT);
    visuals.widgets.active.expansion = 0.0;

    // Open popups / combo boxes.
    visuals.widgets.open.bg_fill = BG_INPUT;
    visuals.widgets.open.weak_bg_fill = BG_INPUT;
    visuals.widgets.open.bg_stroke = egui::Stroke::new(BORDER_WIDTH, ACCENT_HOVER);
    visuals.widgets.open.fg_stroke = egui::Stroke::new(BORDER_WIDTH, TEXT_PRIMARY);
    visuals.widgets.open.rounding = egui::Rounding::same(RADIUS_INPUT);
    visuals.widgets.open.expansion = 0.0;

    style.visuals = visuals;

    // Spacing scale and wrapping: labels wrap at the available width so no
    // status, banner or disclaimer text is cut off at 100/125/150% DPI.
    style.spacing.item_spacing = egui::vec2(SPACE_MD, SPACE_MD);
    style.spacing.window_margin = egui::Margin::symmetric(WINDOW_MARGIN, WINDOW_MARGIN);
    style.spacing.indent = INDENT;
    style.spacing.interact_size = egui::vec2(INTERACT_W, INTERACT_H);
    style.spacing.button_padding = egui::vec2(PAD_BUTTON_X, PAD_BUTTON_Y);
    style.wrap_mode = Some(egui::TextWrapMode::Wrap);

    // Typography scale: EB Garamond headings, Figtree UI text, system mono.
    style.text_styles = [
        (
            egui::TextStyle::Heading,
            egui::FontId::new(FONT_HEADING, serif()),
        ),
        (
            egui::TextStyle::Body,
            egui::FontId::new(FONT_BODY, egui::FontFamily::Proportional),
        ),
        (
            egui::TextStyle::Button,
            egui::FontId::new(FONT_BUTTON, egui::FontFamily::Proportional),
        ),
        (
            egui::TextStyle::Small,
            egui::FontId::new(FONT_SMALL, egui::FontFamily::Proportional),
        ),
        (
            egui::TextStyle::Monospace,
            egui::FontId::new(FONT_MONO, egui::FontFamily::Monospace),
        ),
    ]
    .into();

    ctx.set_style(style);
}

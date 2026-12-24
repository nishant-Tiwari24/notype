/* note-label: NL-SWIFT-974E */
mod app;
mod theme;

fn main() -> eframe::Result<()> {
    let options = eframe::NativeOptions {
        viewport: eframe::egui::ViewportBuilder::default()
            .with_inner_size([theme::DEFAULT_WINDOW_W, theme::DEFAULT_WINDOW_H])
            .with_min_inner_size([theme::MIN_WINDOW_W, theme::MIN_WINDOW_H])
            .with_title("Notype for Windows"),
        ..Default::default()
    };
    eframe::run_native(
        "Notype for Windows",
        options,
        Box::new(|cc| {
            theme::apply(&cc.egui_ctx);
            Ok(Box::new(app::App::new(cc)))
        }),
    )
}

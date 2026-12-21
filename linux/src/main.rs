mod ui;
use gtk::prelude::*;
fn main() -> gtk::glib::ExitCode {
    let app = gtk::Application::builder()
        .application_id("so.notype.linux")
        .build();
    app.connect_activate(|app| {
        if let Some(window) = app.windows().first() {
            window.present();
        } else {
            ui::build(app);
        }
    });
    app.run()
}

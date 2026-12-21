//! StatusNotifierItem / dbusmenu adapter. No polling or desktop modifications.
use std::{collections::HashMap, sync::Arc, time::Duration};
use tokio::sync::oneshot;
use zbus::{
    wire::{OwnedObjectPath, OwnedVariant, Variant},
    Connection, Proxy,
};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Action {
    Open,
    Toggle,
    Cancel,
    Quit,
}
type Dispatch = Arc<dyn Fn(Action) + Send + Sync>;
type Properties = HashMap<String, OwnedVariant>;
type Layout = (i32, Properties, Vec<OwnedVariant>);
const ITEMS: [(i32, &str, Action); 4] = [
    (1, "Open Notype", Action::Open),
    (2, "Start / stop dictation", Action::Toggle),
    (3, "Cancel dictation", Action::Cancel),
    (4, "Quit Notype", Action::Quit),
];
fn value(text: &str) -> OwnedVariant {
    Variant::from(text)
        .try_to_owned()
        .expect("static menu string")
}
fn properties(id: i32, names: &[String]) -> zbus::fdo::Result<Properties> {
    let mut props = if id == 0 {
        Properties::from([("children-display".into(), value("submenu"))])
    } else {
        let (_, label, _) = ITEMS
            .iter()
            .find(|item| item.0 == id)
            .ok_or_else(|| zbus::fdo::Error::InvalidArgs("Unknown menu item".into()))?;
        Properties::from([
            ("label".into(), value(label)),
            ("enabled".into(), true.into()),
            ("visible".into(), true.into()),
        ])
    };
    if !names.is_empty() {
        props.retain(|key, _| names.contains(key));
    }
    Ok(props)
}
struct Menu(Dispatch);
#[zbus::interface(name = "com.canonical.dbusmenu")]
impl Menu {
    #[zbus(property)]
    fn version(&self) -> u32 {
        3
    }
    #[zbus(property)]
    fn text_direction(&self) -> &str {
        "ltr"
    }
    #[zbus(property)]
    fn status(&self) -> &str {
        "normal"
    }
    #[zbus(property)]
    fn icon_theme_path(&self) -> Vec<String> {
        Vec::new()
    }
    fn get_layout(
        &self,
        parent_id: i32,
        recursion_depth: i32,
        property_names: Vec<String>,
    ) -> zbus::fdo::Result<(u32, Layout)> {
        let props = properties(parent_id, &property_names)?;
        let mut children = Vec::new();
        if parent_id == 0 && recursion_depth != 0 {
            for (id, _, _) in ITEMS {
                let child: Layout = (id, properties(id, &property_names)?, Vec::new());
                children.push(
                    Variant::from(child)
                        .try_to_owned()
                        .map_err(|_| zbus::fdo::Error::Failed("Menu encoding failed".into()))?,
                );
            }
        }
        Ok((1, (parent_id, props, children)))
    }
    fn get_group_properties(
        &self,
        ids: Vec<i32>,
        property_names: Vec<String>,
    ) -> Vec<(i32, Properties)> {
        let ids = if ids.is_empty() {
            (0..=4).collect()
        } else {
            ids
        };
        ids.into_iter()
            .filter_map(|id| properties(id, &property_names).ok().map(|p| (id, p)))
            .collect()
    }
    fn get_property(&self, id: i32, name: &str) -> zbus::fdo::Result<OwnedVariant> {
        properties(id, &[])?
            .remove(name)
            .ok_or_else(|| zbus::fdo::Error::InvalidArgs("Unknown property".into()))
    }
    fn event(
        &self,
        id: i32,
        event_id: &str,
        _data: OwnedVariant,
        _timestamp: u32,
    ) -> zbus::fdo::Result<()> {
        let (_, _, action) = ITEMS
            .iter()
            .find(|item| item.0 == id)
            .ok_or_else(|| zbus::fdo::Error::InvalidArgs("Unknown menu item".into()))?;
        if event_id == "clicked" {
            (self.0)(*action);
        }
        Ok(())
    }
    fn event_group(&self, events: Vec<(i32, String, OwnedVariant, u32)>) -> Vec<i32> {
        events
            .into_iter()
            .filter_map(|(id, event, data, time)| {
                self.event(id, &event, data, time).err().map(|_| id)
            })
            .collect()
    }
    fn about_to_show(&self, id: i32) -> zbus::fdo::Result<bool> {
        properties(id, &[])?;
        Ok(false)
    }
    fn about_to_show_group(&self, ids: Vec<i32>) -> (Vec<i32>, Vec<i32>) {
        (
            Vec::new(),
            ids.into_iter()
                .filter(|id| properties(*id, &[]).is_err())
                .collect(),
        )
    }
}
struct Item(Dispatch);
type Pixmaps = Vec<(i32, i32, Vec<u8>)>;
#[zbus::interface(name = "org.kde.StatusNotifierItem")]
impl Item {
    #[zbus(property)]
    fn category(&self) -> &str {
        "ApplicationStatus"
    }
    #[zbus(property)]
    fn id(&self) -> &str {
        "notype"
    }
    #[zbus(property)]
    fn title(&self) -> &str {
        "Notype"
    }
    #[zbus(property)]
    fn status(&self) -> &str {
        "Active"
    }
    #[zbus(property)]
    fn window_id(&self) -> u32 {
        0
    }
    #[zbus(property)]
    fn icon_name(&self) -> &str {
        "audio-input-microphone"
    }
    #[zbus(property)]
    fn icon_pixmap(&self) -> Pixmaps {
        Vec::new()
    }
    #[zbus(property)]
    fn overlay_icon_name(&self) -> &str {
        ""
    }
    #[zbus(property)]
    fn overlay_icon_pixmap(&self) -> Pixmaps {
        Vec::new()
    }
    #[zbus(property)]
    fn attention_icon_name(&self) -> &str {
        "audio-input-microphone"
    }
    #[zbus(property)]
    fn attention_icon_pixmap(&self) -> Pixmaps {
        Vec::new()
    }
    #[zbus(property)]
    fn attention_movie_name(&self) -> &str {
        ""
    }
    #[zbus(property)]
    fn item_is_menu(&self) -> bool {
        false
    }
    #[zbus(property)]
    fn menu(&self) -> OwnedObjectPath {
        OwnedObjectPath::try_from("/Menu").expect("static path")
    }
    #[zbus(property)]
    fn tool_tip(&self) -> (String, Pixmaps, String, String) {
        (
            "audio-input-microphone".into(),
            Vec::new(),
            "Notype".into(),
            "Voice dictation".into(),
        )
    }
    fn activate(&self, _x: i32, _y: i32) {
        (self.0)(Action::Open);
    }
    fn secondary_activate(&self, _x: i32, _y: i32) {
        (self.0)(Action::Toggle);
    }
    // Hosts normally render the exported Menu. Hosts lacking that support open
    // the functional main window instead of a dead right-click action.
    fn context_menu(&self, _x: i32, _y: i32) {
        (self.0)(Action::Open);
    }
    fn scroll(&self, _delta: i32, _orientation: &str) {}
}
pub fn start(
    dispatch: impl Fn(Action) + Send + Sync + 'static,
    availability: impl Fn(bool) + Send + 'static,
) -> oneshot::Sender<()> {
    let (stop, stopped) = oneshot::channel();
    std::thread::spawn(move || {
        if let Ok(runtime) = tokio::runtime::Builder::new_current_thread()
            .enable_all()
            .build()
        {
            runtime.block_on(async {
                let dispatch: Dispatch = Arc::new(dispatch);
                let setup = async {
                    let connection = zbus::connection::Builder::session()
                        .serve_at("/StatusNotifierItem", Item(dispatch.clone()))
                        .serve_at("/Menu", Menu(dispatch))
                        .build()
                        .await?;
                    let watcher = Proxy::new(
                        &connection,
                        "org.kde.StatusNotifierWatcher",
                        "/StatusNotifierWatcher",
                        "org.kde.StatusNotifierWatcher",
                    )
                    .await?;
                    let _: () = watcher
                        .call("RegisterStatusNotifierItem", &("/StatusNotifierItem",))
                        .await?;
                    Ok::<Connection, zbus::Error>(connection)
                };
                match tokio::time::timeout(Duration::from_secs(3), setup).await {
                    Ok(Ok(connection)) => {
                        availability(true);
                        let _ = stopped.await;
                        let _ = connection.close().await;
                    }
                    _ => availability(false),
                }
            });
        } else {
            availability(false);
        }
    });
    stop
}

//! Scout desktop shell.
//!
//! T0.4 is deliberately the smallest thing that proves the shell builds: one
//! window titled Scout and a tray icon with a Quit item. The core sidecar
//! (T1.28), the IPC handshake (T1.25) and the orb (F9) each arrive with their
//! own task.

use tauri::menu::{Menu, MenuItem};
use tauri::tray::TrayIconBuilder;
use tauri::Manager;

/// Build and run the shell.
///
/// # Panics
///
/// Panics if the bundled window icon or the tray cannot be created: without
/// either of them there is no interface to recover into.
#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .setup(|app| {
            let quit = MenuItem::with_id(app, "quit", "Quit Scout", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&quit])?;

            let icon = app
                .default_window_icon()
                .cloned()
                .expect("bundle must provide a default window icon");

            TrayIconBuilder::with_id("scout-tray")
                .icon(icon)
                .tooltip("Scout")
                .menu(&menu)
                .show_menu_on_left_click(false)
                .on_menu_event(|app, event| {
                    if event.id.as_ref() == "quit" {
                        app.exit(0);
                    }
                })
                .build(app)?;

            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("failed to start the Scout shell");
}

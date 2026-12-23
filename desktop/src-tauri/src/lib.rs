//! Scout desktop shell.
//!
//! One window, a tray icon, the push-to-talk hotkey (T1.1) and the core
//! sidecar (T1.28). The orb (F9) arrives with its own task.

mod hotkey;
mod sidecar;

use tauri::menu::{Menu, MenuItem};
use tauri::tray::TrayIconBuilder;

/// Build and run the shell.
///
/// # Panics
///
/// Panics if the bundled window icon or the tray cannot be created: without
/// either of them there is no interface to recover into.
#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_global_shortcut::Builder::new().build())
        .manage(sidecar::CoreProcess::default())
        .invoke_handler(tauri::generate_handler![
            sidecar::start_core,
            sidecar::stop_core
        ])
        .setup(|app| {
            // A hotkey another application already holds is a clash to report,
            // not a reason to refuse to start: Ctrl+Space (T1.9) and the tray
            // still work without it.
            if let Err(error) = hotkey::register(app.handle(), hotkey::DEFAULT_HOTKEY) {
                eprintln!("scout: push-to-talk hotkey unavailable: {error}");
            }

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

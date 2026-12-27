//! Scout desktop shell.
//!
//! Two windows, Scout's own and the orb (T3.33), the tray icon and menu (T1.27), the
//! push-to-talk hotkey (T1.1) and the core sidecar (T1.28). Everything the user sees is drawn by the
//! webview; this crate only starts things and passes events on.

mod hotkey;
mod orb;
mod remote;
mod sidecar;
mod signed;
mod tray;
mod updates;
mod window;

/// Build and run the shell.
///
/// # Panics
///
/// Panics if the shell cannot start at all: with no window and no tray there
/// is no interface to recover into.
#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_global_shortcut::Builder::new().build())
        .plugin(tauri_plugin_notification::init())
        .plugin(tauri_plugin_updater::Builder::new().build())
        .manage(sidecar::CoreProcess::default())
        .manage(hotkey::Current::default())
        .manage(orb::Orb::default())
        .manage(tray::Tray::default())
        .manage(window::Raised::default())
        .manage(remote::Remote::default())
        .manage(updates::Updates::default())
        .invoke_handler(tauri::generate_handler![
            sidecar::start_core,
            sidecar::stop_core,
            sidecar::store_provider_key,
            sidecar::remove_provider_key,
            hotkey::set_hotkey,
            orb::show_orb,
            orb::orb_now,
            orb::place_orb,
            orb::grab_orb,
            orb::drag_orb,
            orb::drop_orb,
            orb::open_scout,
            tray::quit_shell,
            tray::tell_tray,
            window::raise_scout,
            window::settle_scout,
            window::hide_scout,
            remote::remote_config,
            updates::update_status,
            updates::download_update,
            updates::install_update
        ])
        .setup(|app| {
            // A hotkey another application already holds is a clash to report,
            // not a reason to refuse to start: Ctrl+Space (T1.9) and the tray
            // still work without it.
            if let Err(error) = hotkey::register_default(app.handle()) {
                eprintln!("scout: push-to-talk hotkey unavailable: {error}");
            }

            // Ctrl+Space is held by some IMEs. Losing it costs the typed route
            // and nothing else, so it is reported the same way.
            if let Err(error) =
                hotkey::register_command_box(app.handle(), hotkey::COMMAND_BOX_HOTKEY)
            {
                eprintln!("scout: command box hotkey unavailable: {error}");
            }

            // Scout answers without its orb too, in its own window.
            if let Err(error) = orb::create(app.handle()) {
                eprintln!("scout: the orb cannot be shown: {error}");
            }

            tray::install(app.handle())?;
            window::at_start(app.handle());
            remote::load(app.handle());
            updates::watch(app.handle().clone());

            Ok(())
        })
        .on_window_event(|window, event| {
            // Closing Scout's window puts it away. The connection to the core lives
            // in it, and Quit in the tray is what ends Scout (F9 §4.3).
            if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                api.prevent_close();
                if window.label() == "main" {
                    let _ = window.hide();
                }
            }
        })
        .run(tauri::generate_context!())
        .expect("failed to start the Scout shell");
}

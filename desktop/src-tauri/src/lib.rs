//! Scout desktop shell.
//!
//! One window, the tray icon and menu (T1.27), the push-to-talk hotkey (T1.1)
//! and the core sidecar (T1.28). Everything the user sees is drawn by the
//! webview; this crate only starts things and passes events on.

mod hotkey;
mod remote;
mod sidecar;
mod signed;
mod tray;
mod updates;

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
        .manage(remote::Remote::default())
        .manage(updates::Updates::default())
        .invoke_handler(tauri::generate_handler![
            sidecar::start_core,
            sidecar::stop_core,
            sidecar::store_provider_key,
            sidecar::remove_provider_key,
            hotkey::set_hotkey,
            tray::quit_shell,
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

            tray::install(app.handle())?;
            remote::load(app.handle());
            updates::watch(app.handle().clone());

            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("failed to start the Scout shell");
}

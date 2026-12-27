//! The tray icon and its menu (T1.27).
//!
//! F9 §4.3 names four entries: open the panel, mute or unmute the microphone,
//! enable or disable the wake word, and quit. Each one **emits an event to the
//! webview** rather than doing anything itself, for the same reason the shell
//! has no plugins: the core decides, the shell asks. Quit is the exception, and
//! even that asks the core to shut down first.
//!
//! The two toggles carry their new value in the event. Reading it from a menu
//! item's label would make the label the state, and a label that drifts from
//! the core's actual state is how a muted microphone comes to look live.

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;

use tauri::menu::{Menu, MenuItem};
use tauri::tray::TrayIconBuilder;
use tauri::{AppHandle, Emitter, Manager, Runtime};

/// The user asked to see the panel.
pub const EVENT_SHOW: &str = "scout://show-panel";
/// The user asked to mute or unmute. Payload: `true` when muting.
pub const EVENT_MUTE: &str = "scout://set-mute";
/// The user asked to turn the wake word on or off. Payload: `true` when on.
pub const EVENT_WAKE_WORD: &str = "scout://set-wake-word";
/// The user asked to quit. The webview tells the core before the app exits.
pub const EVENT_QUIT: &str = "scout://quit";

/// Emitted when "Plugins" is chosen: the webview opens the plugins screen.
///
/// A menu item rather than a button in the window, because the window is an
/// orb: F10 §6 says every path into approving a plugin is a click here, so
/// there has to be a click to make (T2.3).
pub const EVENT_PLUGINS: &str = "scout://show-plugins";

/// Emitted when "What Scout remembers" is chosen: the webview opens the memory
/// panel.
///
/// Here for the same reason as Plugins (T2.20). The `memory` plugin refuses to
/// forget anything in a turn that has read the screen or a page and tells the
/// user they can still forget it from the panel -- so there has to be a way to
/// open the panel that does not go through saying anything to Scout.
pub const EVENT_MEMORY: &str = "scout://show-memory";

/// Emitted when "What Scout did" is chosen: the webview opens the action log.
///
/// The only way in (T3.2). No tool reads the log or undoes an action, because a
/// model that could take back an action could hide one (F17 §6).
pub const EVENT_LOG: &str = "scout://show-log";

/// Emitted when "Usage and privacy" is chosen: the webview opens the usage
/// numbers (T3.17). No tool reads them, so this is the way in.
pub const EVENT_USAGE: &str = "scout://show-usage";

/// Exit the shell, once the webview has stopped the core.
///
/// Quitting is two steps in a fixed order -- stop the child, then exit -- and
/// the webview drives both so that the core is never orphaned by a shell that
/// exited first.
#[tauri::command]
pub fn quit_shell<R: Runtime>(app: AppHandle<R>) {
    app.exit(0);
}

/// Build the tray icon and its menu.
///
/// # Errors
///
/// Returns an error if the icon or the menu cannot be created: with neither
/// there is no way to reach Scout once the window is hidden.
pub fn install<R: Runtime>(app: &AppHandle<R>) -> tauri::Result<()> {
    let show = MenuItem::with_id(app, "show", "Open Scout", true, None::<&str>)?;
    let mute = MenuItem::with_id(app, "mute", "Mute the microphone", true, None::<&str>)?;
    let wake = MenuItem::with_id(app, "wake", "Turn off the wake word", true, None::<&str>)?;
    let plugins = MenuItem::with_id(app, "plugins", "Plugins", true, None::<&str>)?;
    let memory = MenuItem::with_id(app, "memory", "What Scout remembers", true, None::<&str>)?;
    let log = MenuItem::with_id(app, "log", "What Scout did", true, None::<&str>)?;
    let usage = MenuItem::with_id(app, "usage", "Usage and privacy", true, None::<&str>)?;
    let place = MenuItem::with_id(app, "orb", "Move the orb", true, None::<&str>)?;
    let quit = MenuItem::with_id(app, "quit", "Quit Scout", true, None::<&str>)?;
    let menu = Menu::with_items(
        app,
        &[
            &show, &mute, &wake, &plugins, &memory, &log, &usage, &place, &quit,
        ],
    )?;

    let icon = app.default_window_icon().cloned().ok_or_else(|| {
        tauri::Error::InvalidIcon(std::io::Error::other("no default window icon"))
    })?;

    let muted = Arc::new(AtomicBool::new(false));
    let wake_word = Arc::new(AtomicBool::new(true));

    // The only place it is made: naming it in `tauri.conf.json` as well puts a second
    // icon in the tray, one that does nothing.
    TrayIconBuilder::with_id("scout-tray")
        .icon(icon)
        .tooltip("Scout")
        .menu(&menu)
        .show_menu_on_left_click(false)
        .on_menu_event(move |app, event| match event.id.as_ref() {
            "show" => {
                let _ = app.emit(EVENT_SHOW, ());
                if let Some(window) = app.get_webview_window("main") {
                    let _ = window.show();
                    let _ = window.set_focus();
                }
            }
            "mute" => {
                // The new value, not the label: a label that drifts from the
                // core's state is how a muted microphone comes to look live.
                let next = !muted.load(Ordering::Relaxed);
                muted.store(next, Ordering::Relaxed);
                let _ = mute.set_text(if next {
                    "Unmute the microphone"
                } else {
                    "Mute the microphone"
                });
                let _ = app.emit(EVENT_MUTE, next);
            }
            "wake" => {
                let next = !wake_word.load(Ordering::Relaxed);
                wake_word.store(next, Ordering::Relaxed);
                let _ = wake.set_text(if next {
                    "Turn off the wake word"
                } else {
                    "Turn on the wake word"
                });
                let _ = app.emit(EVENT_WAKE_WORD, next);
            }
            "plugins" => {
                let _ = app.emit(EVENT_PLUGINS, ());
                if let Some(window) = app.get_webview_window("main") {
                    let _ = window.show();
                    let _ = window.set_focus();
                }
            }
            "memory" => {
                let _ = app.emit(EVENT_MEMORY, ());
                if let Some(window) = app.get_webview_window("main") {
                    let _ = window.show();
                    let _ = window.set_focus();
                }
            }
            "log" => {
                let _ = app.emit(EVENT_LOG, ());
                if let Some(window) = app.get_webview_window("main") {
                    let _ = window.show();
                    let _ = window.set_focus();
                }
            }
            "usage" => {
                let _ = app.emit(EVENT_USAGE, ());
                if let Some(window) = app.get_webview_window("main") {
                    let _ = window.show();
                    let _ = window.set_focus();
                }
            }
            "orb" => crate::orb::move_it(app),
            "quit" => {
                // F9 AC9: the core is asked to shut down, and both processes
                // exit. The webview sends `shutdown` and then exits; if it
                // cannot, the core dies with its parent's pipe anyway.
                let _ = app.emit(EVENT_QUIT, ());
            }
            _ => {}
        })
        .build(app)?;

    Ok(())
}

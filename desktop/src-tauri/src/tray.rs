//! The tray icon and its menu (F9 §4.3).
//!
//! Nothing here acts: the shell asks the core (`02-architecture.md` §3), through the
//! webview, which has the connection. What the menu says about the microphone and the
//! wake word is what the core last said, never what was last clicked.

use std::sync::Mutex;

use tauri::menu::{Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Emitter, Manager, Runtime, State, Wry};

/// Asks for the microphone to be muted or not. Payload: `true` to mute.
pub const EVENT_MUTE: &str = "scout://set-mute";

/// Asks for the wake word to be on or off. Payload: `true` for on.
pub const EVENT_WAKE_WORD: &str = "scout://set-wake-word";

/// Asks for Scout to stop, core first.
/// Sent when "Settings" is chosen, once the window is open. No payload.
pub const EVENT_SETTINGS: &str = "scout://settings";
pub const EVENT_QUIT: &str = "scout://quit";

struct Switches {
    mute: MenuItem<Wry>,
    wake: MenuItem<Wry>,
    muted: bool,
    wake_word: bool,
}

/// The two items that change, and what the core last said about each.
#[derive(Default)]
pub struct Tray(Mutex<Option<Switches>>);

fn mute_words(muted: bool) -> &'static str {
    if muted {
        "Turn the microphone on"
    } else {
        "Turn the microphone off"
    }
}

fn wake_words(on: bool) -> &'static str {
    if on {
        "Turn the wake word off"
    } else {
        "Turn the wake word on"
    }
}

/// Exit the shell, once the webview has stopped the core.
///
/// Quitting is two steps in a fixed order -- stop the child, then exit -- and
/// the webview drives both so that the core is never orphaned by a shell that
/// exited first.
#[tauri::command]
pub fn quit_shell<R: Runtime>(app: AppHandle<R>) {
    app.exit(0);
}

/// Make the menu say what the core says.
///
/// # Errors
///
/// Returns an error when the menu cannot be changed.
#[tauri::command]
pub fn tell_tray(tray: State<'_, Tray>, muted: bool, wake_word: bool) -> Result<(), String> {
    let mut held = tray
        .0
        .lock()
        .map_err(|_| "the tray lock was poisoned".to_string())?;
    if let Some(switches) = held.as_mut() {
        switches.muted = muted;
        switches.wake_word = wake_word;
        switches
            .mute
            .set_text(mute_words(muted))
            .and_then(|()| switches.wake.set_text(wake_words(wake_word)))
            .map_err(|error| error.to_string())?;
    }
    Ok(())
}

/// Build the tray icon and its menu.
///
/// # Errors
///
/// Returns an error if the icon or the menu cannot be created: with neither
/// there is no way to reach Scout once the window is hidden.
pub fn install(app: &AppHandle<Wry>) -> tauri::Result<()> {
    let item = |id: &str, words: &str| MenuItem::with_id(app, id, words, true, None::<&str>);
    let show = item("show", "Open Scout")?;
    let mute = item("mute", mute_words(false))?;
    let wake = item("wake", wake_words(false))?;
    let place = item("orb", "Move the orb")?;
    let settings = item("settings", "Settings")?;
    let quit = item("quit", "Quit Scout")?;
    let line = || PredefinedMenuItem::separator(app);
    let menu = Menu::with_items(
        app,
        &[
            &show,
            &settings,
            &line()?,
            &mute,
            &wake,
            &place,
            &line()?,
            &quit,
        ],
    )?;

    let icon = app.default_window_icon().cloned().ok_or_else(|| {
        tauri::Error::InvalidIcon(std::io::Error::other("no default window icon"))
    })?;

    if let Ok(mut held) = app.state::<Tray>().0.lock() {
        *held = Some(Switches {
            mute,
            wake,
            muted: false,
            wake_word: false,
        });
    }

    // The only place it is made: naming it in `tauri.conf.json` as well puts a second
    // icon in the tray, one that does nothing.
    TrayIconBuilder::with_id("scout-tray")
        .icon(icon)
        .tooltip("Scout")
        .menu(&menu)
        .show_menu_on_left_click(false)
        .on_tray_icon_event(|icon, event| {
            if let TrayIconEvent::Click {
                button: MouseButton::Left,
                button_state: MouseButtonState::Up,
                ..
            } = event
            {
                crate::window::open(icon.app_handle());
            }
        })
        .on_menu_event(|app, event| match event.id.as_ref() {
            "show" => crate::window::open(app),
            "mute" => ask(app, EVENT_MUTE, |now| !now.muted),
            "wake" => ask(app, EVENT_WAKE_WORD, |now| !now.wake_word),
            "orb" => crate::orb::move_it(app),
            "settings" => {
                crate::window::open(app);
                let _ = app.emit(EVENT_SETTINGS, ());
            }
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

/// Ask for the opposite of what is. The words change when the core has done it.
fn ask(app: &AppHandle<Wry>, event: &str, wanted: fn(&Switches) -> bool) {
    let tray = app.state::<Tray>();
    let wanted = tray.0.lock().ok().and_then(|now| now.as_ref().map(wanted));
    if let Some(wanted) = wanted {
        let _ = app.emit(event, wanted);
    }
}

#[cfg(test)]
mod tests {
    use super::{mute_words, wake_words};

    #[test]
    fn each_item_offers_what_is_not_so_now() {
        assert!(mute_words(true).ends_with("on"));
        assert!(mute_words(false).ends_with("off"));
        assert!(wake_words(true).ends_with("off"));
        assert!(wake_words(false).ends_with("on"));
    }
}

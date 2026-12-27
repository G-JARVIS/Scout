//! Push-to-talk hotkey (T1.1).
//!
//! Registered through the **standard Windows hotkey API** (`RegisterHotKey`,
//! which is what `tauri-plugin-global-shortcut` uses), not a low-level
//! keyboard hook. That choice is the task, and the reason is not performance:
//! a `WH_KEYBOARD_LL` hook sees every keystroke in every application, which is
//! a keylogger whatever the intent behind it. `RegisterHotKey` tells Windows
//! which single combination Scout wants and gives it nothing else.
//!
//! The cost is that the combination must be free. Windows refuses a
//! registration another application already holds, and Scout reports the clash
//! rather than fighting for the key.

use std::str::FromStr;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};

use tauri::{AppHandle, Emitter, Manager, Runtime, State};
use tauri_plugin_global_shortcut::{GlobalShortcutExt, Shortcut, ShortcutState};

/// `Ctrl+Alt+Space` on Windows, as `docs/specs/features/F1-activation.md` says.
///
/// `CmdOrCtrl` keeps one spelling across platforms; the shell only ships on
/// Windows today, where it is Ctrl.
pub const DEFAULT_HOTKEY: &str = "CmdOrCtrl+Alt+Space";

/// `Ctrl+Space`, which opens the command box (F3 §4.1).
///
/// A separate key from the push-to-talk one, and deliberately not a modifier
/// away from it: the two do different things, and a user who means to type
/// should not start a recording by missing Alt.
pub const COMMAND_BOX_HOTKEY: &str = "CmdOrCtrl+Space";

/// Sent when the command box key is pressed. No payload: the box has no
/// options, and the shell decides what to do with an open capture (F3 §12).
pub const EVENT_COMMAND_BOX: &str = "scout://command-box";

/// Sent when the key goes down. Payload: [`CaptureStart`].
pub const EVENT_CAPTURE_START: &str = "scout://capture-start";
/// Sent when the key comes up. Payload: [`CaptureStop`].
pub const EVENT_CAPTURE_STOP: &str = "scout://capture-stop";

/// What the webview receives when a capture should begin.
#[derive(Clone, serde::Serialize)]
pub struct CaptureStart {
    /// Always `hotkey` here; the wake word (T1.3) and the tray use their own.
    pub trigger: &'static str,
    /// Dictation is chosen explicitly, never guessed (F5).
    pub dictation: bool,
}

/// What the webview receives when a capture should end.
#[derive(Clone, serde::Serialize)]
pub struct CaptureStop {
    pub reason: &'static str,
}

/// Tracks whether the key is currently held.
///
/// Windows repeats a hotkey while it is held down, so `Pressed` arrives many
/// times for one press. Without this, one held key would open a capture per
/// repeat — and the core would see a stream of triggers rather than one.
#[derive(Debug, Default)]
pub struct PressState {
    down: AtomicBool,
}

impl PressState {
    #[must_use]
    pub fn new() -> Self {
        Self {
            down: AtomicBool::new(false),
        }
    }

    /// Returns true only for the first press of a hold.
    pub fn press(&self) -> bool {
        !self.down.swap(true, Ordering::SeqCst)
    }

    /// Returns true only if the key was actually down.
    pub fn release(&self) -> bool {
        self.down.swap(false, Ordering::SeqCst)
    }

    /// Whether the key is held right now.
    ///
    /// Only the tests read this today. The orb needs it to show a held key
    /// (F9), which is why it is here rather than inlined into the handler.
    #[cfg(test)]
    pub fn is_down(&self) -> bool {
        self.down.load(Ordering::SeqCst)
    }
}

/// Parse a hotkey as written in settings.
///
/// # Errors
///
/// Returns the combination back when it cannot be parsed, so the caller can
/// tell the user which setting is wrong rather than failing silently.
pub fn parse(combination: &str) -> Result<Shortcut, String> {
    Shortcut::from_str(combination).map_err(|_| format!("{combination} is not a valid hotkey"))
}

/// The push-to-talk hotkey in force, if Windows gave one.
#[derive(Default)]
pub struct Current(Mutex<Option<Shortcut>>);

/// Use another push-to-talk hotkey, at once (F18 settings screen).
///
/// The new one is taken before the old one is given back, so that a combination
/// another application holds leaves the user with the hotkey they had.
///
/// # Errors
///
/// Returns one sentence for the user when the combination cannot be used.
#[tauri::command]
pub fn set_hotkey(
    app: AppHandle,
    current: State<'_, Current>,
    combination: String,
) -> Result<(), String> {
    let wanted = parse(&combination)?;
    if parse(COMMAND_BOX_HOTKEY) == Ok(wanted) {
        return Err("Ctrl+Space already opens the command box.".to_string());
    }
    let mut held = current
        .0
        .lock()
        .map_err(|_| "The hotkey could not be changed.".to_string())?;
    if *held == Some(wanted) {
        return Ok(());
    }
    register(&app, wanted)
        .map_err(|_| "Another app is using that hotkey. Choose a different one.".to_string())?;
    if let Some(old) = held.replace(wanted) {
        // A key held down while it is changed would never be let go of.
        if let Some(state) = app.try_state::<Arc<PressState>>() {
            state.release();
        }
        app.global_shortcut()
            .unregister(old)
            .map_err(|error| format!("The old hotkey could not be let go: {error}"))?;
    }
    Ok(())
}

/// Register the hotkey a new Scout has, until the core says what was chosen.
///
/// # Errors
///
/// Returns an error when Windows refuses it. [`set_hotkey`] can still be used.
pub fn register_default<R: Runtime>(app: &AppHandle<R>) -> Result<(), String> {
    let shortcut = parse(DEFAULT_HOTKEY)?;
    register(app, shortcut)?;
    if let Ok(mut held) = app.state::<Current>().0.lock() {
        *held = Some(shortcut);
    }
    Ok(())
}

/// Register the push-to-talk hotkey and emit capture events while it is held.
///
/// # Errors
///
/// Returns an error when Windows refuses it, which usually means another
/// application already holds it.
fn register<R: Runtime>(app: &AppHandle<R>, shortcut: Shortcut) -> Result<(), String> {
    let state: Arc<PressState> = app.try_state::<Arc<PressState>>().map_or_else(
        || Arc::new(PressState::new()),
        |state| state.inner().clone(),
    );

    let handler_state = state.clone();
    app.global_shortcut()
        .on_shortcut(shortcut, move |app, _shortcut, event| match event.state() {
            ShortcutState::Pressed => {
                if handler_state.press() {
                    let _ = app.emit(
                        EVENT_CAPTURE_START,
                        CaptureStart {
                            trigger: "hotkey",
                            dictation: false,
                        },
                    );
                }
            }
            ShortcutState::Released => {
                if handler_state.release() {
                    let _ = app.emit(
                        EVENT_CAPTURE_STOP,
                        CaptureStop {
                            reason: "hotkey_released",
                        },
                    );
                }
            }
        })
        .map_err(|error| format!("Windows refused the hotkey: {error}"))?;

    app.manage(state);
    Ok(())
}

/// Register the command box hotkey (T1.9).
///
/// Only the press matters. Push-to-talk tracks the release because the key is
/// held for the length of the recording; the box opens and stays open until
/// Escape, so a release handler would have nothing to do.
///
/// # Errors
///
/// Returns an error when the combination cannot be parsed or Windows refuses
/// it, which usually means another application already holds it. `Ctrl+Space`
/// is held by some IMEs, so this failing is expected on those machines and the
/// caller must keep running without it.
pub fn register_command_box<R: Runtime>(
    app: &AppHandle<R>,
    combination: &str,
) -> Result<(), String> {
    let shortcut = parse(combination)?;

    app.global_shortcut()
        .on_shortcut(shortcut, move |app, _shortcut, event| {
            if event.state() == ShortcutState::Pressed {
                crate::window::open(app);
                let _ = app.emit(EVENT_COMMAND_BOX, ());
            }
        })
        .map_err(|error| format!("Windows refused the hotkey {combination}: {error}"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_default_hotkey_parses() {
        assert!(parse(DEFAULT_HOTKEY).is_ok());
    }

    #[test]
    fn the_command_box_hotkey_parses() {
        assert!(parse(COMMAND_BOX_HOTKEY).is_ok());
    }

    #[test]
    fn the_two_hotkeys_are_not_the_same_key() {
        // A box that opened on the push-to-talk key would take the recording's
        // place, and the user would find out by losing a command.
        assert_ne!(DEFAULT_HOTKEY, COMMAND_BOX_HOTKEY);
    }

    #[test]
    fn other_sensible_combinations_parse() {
        for combination in ["Alt+Space", "CmdOrCtrl+Shift+S", "F9"] {
            assert!(parse(combination).is_ok(), "{combination}");
        }
    }

    #[test]
    fn a_hotkey_reads_the_same_as_the_core_stores_it() {
        // `scout.preferences` keeps one spelling, and this is what reads it.
        assert_eq!(parse("ctrl+alt+space"), parse(DEFAULT_HOTKEY));
        for stored in ["ctrl+shift+k", "ctrl+alt+shift+7", "alt+space", "f24"] {
            assert!(parse(stored).is_ok(), "{stored}");
        }
    }

    #[test]
    fn nonsense_is_refused_with_the_combination_in_the_message() {
        let error = parse("Ctrl+Alt+Banana").expect_err("banana is not a key");

        assert!(error.contains("Ctrl+Alt+Banana"));
    }

    #[test]
    fn an_empty_combination_is_refused() {
        assert!(parse("").is_err());
    }

    #[test]
    fn a_held_key_presses_once() {
        let state = PressState::new();

        assert!(state.press(), "the first press opens a capture");
        assert!(!state.press(), "a repeat while held must not open another");
        assert!(!state.press());
        assert!(state.is_down());
    }

    #[test]
    fn releasing_a_held_key_stops_once() {
        let state = PressState::new();
        state.press();

        assert!(state.release(), "the release ends the capture");
        assert!(!state.release(), "a second release must do nothing");
        assert!(!state.is_down());
    }

    #[test]
    fn a_release_without_a_press_does_nothing() {
        let state = PressState::new();

        assert!(!state.release());
    }

    #[test]
    fn press_and_release_can_repeat() {
        let state = PressState::new();

        for _ in 0..3 {
            assert!(state.press());
            assert!(state.release());
        }
    }
}

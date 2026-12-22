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
use std::sync::Arc;

use tauri::{AppHandle, Emitter, Manager, Runtime};
use tauri_plugin_global_shortcut::{GlobalShortcutExt, Shortcut, ShortcutState};

/// `Ctrl+Alt+Space` on Windows, as `docs/specs/features/F1-activation.md` says.
///
/// `CmdOrCtrl` keeps one spelling across platforms; the shell only ships on
/// Windows today, where it is Ctrl.
pub const DEFAULT_HOTKEY: &str = "CmdOrCtrl+Alt+Space";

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

/// Register the push-to-talk hotkey and emit capture events while it is held.
///
/// # Errors
///
/// Returns an error when the combination cannot be parsed or Windows refuses
/// it, which usually means another application already holds it.
pub fn register<R: Runtime>(app: &AppHandle<R>, combination: &str) -> Result<(), String> {
    let shortcut = parse(combination)?;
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
        .map_err(|error| format!("Windows refused the hotkey {combination}: {error}"))?;

    app.manage(state);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_default_hotkey_parses() {
        assert!(parse(DEFAULT_HOTKEY).is_ok());
    }

    #[test]
    fn other_sensible_combinations_parse() {
        for combination in ["Alt+Space", "CmdOrCtrl+Shift+S", "F9"] {
            assert!(parse(combination).is_ok(), "{combination}");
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

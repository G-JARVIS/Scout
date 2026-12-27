//! Scout's own window: opened by the user, or by a question (F9 §4).
//!
//! A question comes up in front of everything, because an action is waiting for the
//! answer. It does not take the focus: somebody halfway through a sentence would have
//! their next Enter land on it.

use std::sync::atomic::{AtomicBool, Ordering};

use tauri::{AppHandle, Manager, Runtime, State};

use crate::sidecar::CoreProcess;

const LABEL: &str = "main";

#[link(name = "user32")]
extern "system" {
    /// Let one other program choose the window in front, until the user next does
    /// something. The core needs it to go back to where a draft belongs.
    fn AllowSetForegroundWindow(process: u32) -> i32;
}

/// Whether it was a question that brought the window up, so that it goes again after.
#[derive(Default)]
pub struct Raised(AtomicBool);

/// Show Scout and give it the focus, because the user asked for it.
pub fn open<R: Runtime>(app: &AppHandle<R>) {
    app.state::<Raised>().0.store(false, Ordering::Relaxed);
    if let Some(window) = app.get_webview_window(LABEL) {
        let _ = window.show();
        let _ = window.unminimize();
        let _ = window.set_focus();
    }
}

/// Show Scout where it can be seen, and leave the focus where it is.
///
/// # Errors
///
/// Returns an error when the window cannot be shown.
#[tauri::command]
pub fn raise_scout<R: Runtime>(
    app: AppHandle<R>,
    raised: State<'_, Raised>,
    asking: bool,
) -> Result<(), String> {
    let Some(window) = app.get_webview_window(LABEL) else {
        return Ok(());
    };
    let raise = || -> tauri::Result<()> {
        if !window.is_visible()? || window.is_minimized()? {
            raised.0.store(asking, Ordering::Relaxed);
            // Windows gives a shown window the focus unless it cannot have it.
            window.set_focusable(false)?;
            let shown = window.show().and_then(|()| window.unminimize());
            window.set_focusable(true)?;
            shown?;
        }
        window.set_always_on_top(asking)
    };
    raise().map_err(|error| error.to_string())
}

/// The question is over, so the window need not be on top. It goes back to where it was
/// once Scout is `done` with what was allowed, and not before: a draft is typed into the
/// window behind this one, and the core comes back to it from here (F13 §4.3).
#[tauri::command]
pub fn settle_scout<R: Runtime>(
    app: AppHandle<R>,
    raised: State<'_, Raised>,
    core: State<'_, CoreProcess>,
    done: bool,
) {
    if !done {
        if let Some(id) = core.id() {
            // SAFETY: it takes a number and touches no memory of ours. Windows ignores
            // it unless this program is the one in front.
            unsafe { AllowSetForegroundWindow(id) };
        }
    }
    if let Some(window) = app.get_webview_window(LABEL) {
        let _ = window.set_always_on_top(false);
        if done && raised.0.swap(false, Ordering::Relaxed) {
            let _ = window.hide();
        }
    }
}

/// Put Scout's window away. Scout goes on.
#[tauri::command]
pub fn hide_scout<R: Runtime>(app: AppHandle<R>) {
    if let Some(window) = app.get_webview_window(LABEL) {
        let _ = window.hide();
    }
}

//! The orb's window (F9): small, above everything, and never in the way.
//!
//! It cannot take the focus, so a command never types into it or takes the user
//! out of what they were doing. While Scout is idle, clicks go through it to the
//! window underneath. It draws and nothing else: what it shows comes from the main
//! window, which has the connection to the core.

use std::sync::Mutex;

use tauri::{
    AppHandle, Emitter, Manager, PhysicalPosition, PhysicalSize, Runtime, State, WebviewUrl,
    WebviewWindow, WebviewWindowBuilder,
};

const LABEL: &str = "orb";
/// The side of the window. The orb is half of it, and the rest is room for its light.
const SIDE: f64 = 168.0;
/// How far it stays from the edges when nobody has moved it.
const MARGIN: f64 = 8.0;

const EVENT_STATE: &str = "orb://state";
const EVENT_MOVING: &str = "orb://moving";
/// Sent to the main window when the orb was put somewhere. Payload: `[x, y]`.
const EVENT_MOVED: &str = "scout://orb-moved";

/// What the shell may show: the protocol's states and the one only it can know.
const VIEWS: [&str; 8] = [
    "idle",
    "listening",
    "transcribing",
    "thinking",
    "confirming",
    "acting",
    "speaking",
    "disconnected",
];

#[derive(Default)]
struct Now {
    /// The last state, for a window that was still loading when it was sent.
    drawn: Option<Drawn>,
    idle: bool,
    moving: bool,
    /// From the window's corner to the pointer, while the orb is held.
    held: Option<(i32, i32)>,
    through: bool,
}

/// What the orb is doing, kept so that a window is only changed when it has to be.
#[derive(Default)]
pub struct Orb(Mutex<Now>);

#[derive(Clone, serde::Serialize)]
pub struct Drawn {
    view: String,
    level: Option<f64>,
}

/// Make the window. It is shown when it has been given a place.
///
/// # Errors
///
/// Returns an error when the window cannot be made. Scout works without it.
pub fn create<R: Runtime>(app: &AppHandle<R>) -> tauri::Result<()> {
    let window = WebviewWindowBuilder::new(app, LABEL, WebviewUrl::App("orb.html".into()))
        .title("Scout orb")
        .inner_size(SIDE, SIDE)
        .resizable(false)
        .maximizable(false)
        .decorations(false)
        .transparent(true)
        .shadow(false)
        .always_on_top(true)
        .skip_taskbar(true)
        .focusable(false)
        .focused(false)
        .visible(false)
        .build()?;
    window.set_ignore_cursor_events(true)?;
    if let Ok(mut now) = app.state::<Orb>().0.lock() {
        now.through = true;
    }
    Ok(())
}

/// Show a state, and how loud it is.
///
/// # Errors
///
/// Returns an error for a state there is no such thing as.
#[tauri::command]
pub fn show_orb<R: Runtime>(
    app: AppHandle<R>,
    orb: State<'_, Orb>,
    view: String,
    level: Option<f64>,
) -> Result<(), String> {
    if !VIEWS.contains(&view.as_str()) {
        return Err("there is no such state".to_string());
    }
    if let Ok(mut now) = orb.0.lock() {
        now.idle = view == "idle";
        now.drawn = Some(Drawn {
            view: view.clone(),
            level,
        });
        let_through(&app, &mut now);
    }
    app.emit_to(LABEL, EVENT_STATE, Drawn { view, level })
        .map_err(|error| error.to_string())
}

/// What the orb should be showing, for its window to ask once it is listening.
#[tauri::command]
pub fn orb_now(orb: State<'_, Orb>) -> Option<Drawn> {
    orb.0.lock().ok().and_then(|now| now.drawn.clone())
}

/// Clicks go through the orb while it is idle, and not while it is being moved.
fn let_through<R: Runtime>(app: &AppHandle<R>, now: &mut Now) {
    let through = now.idle && !now.moving;
    if through == now.through {
        return;
    }
    if let Some(window) = app.get_webview_window(LABEL) {
        if window.set_ignore_cursor_events(through).is_ok() {
            now.through = through;
        }
    }
}

/// Put the orb where it was left, or in its corner, and show it.
///
/// # Errors
///
/// Returns an error when Windows does not say what screens there are.
#[tauri::command]
pub fn place_orb<R: Runtime>(app: AppHandle<R>, at: Option<(i32, i32)>) -> Result<(), String> {
    let Some(window) = app.get_webview_window(LABEL) else {
        return Ok(());
    };
    let place = || -> tauri::Result<()> {
        let screens: Vec<Area> = window
            .available_monitors()?
            .iter()
            .map(|screen| {
                let area = screen.work_area();
                Area {
                    left: area.position.x,
                    top: area.position.y,
                    right: area.position.x + area.size.width as i32,
                    bottom: area.position.y + area.size.height as i32,
                }
            })
            .collect();
        let PhysicalSize { width, .. } = window.outer_size()?;
        let side = width as i32;
        let main = window.primary_monitor()?;
        let scale = main.as_ref().map_or(1.0, |screen| screen.scale_factor());
        let corner = main.map(|screen| {
            let area = screen.work_area();
            let away = side + (MARGIN * scale) as i32;
            (
                area.position.x + area.size.width as i32 - away,
                area.position.y + area.size.height as i32 - away,
            )
        });
        if let Some((x, y)) = at.and_then(|at| on_a_screen(at, side, &screens)).or(corner) {
            window.set_position(PhysicalPosition::new(x, y))?;
        }
        window.show()
    };
    place().map_err(|error| error.to_string())
}

/// The part of a screen that is not the taskbar.
#[derive(Clone, Copy)]
struct Area {
    left: i32,
    top: i32,
    right: i32,
    bottom: i32,
}

/// The nearest place that is wholly on the screen the orb's middle is on.
///
/// None when that screen is not there any more, such as one at a desk elsewhere.
fn on_a_screen((x, y): (i32, i32), side: i32, screens: &[Area]) -> Option<(i32, i32)> {
    let (middle_x, middle_y) = (x.checked_add(side / 2)?, y.checked_add(side / 2)?);
    let area = screens.iter().find(|area| {
        (area.left..area.right).contains(&middle_x) && (area.top..area.bottom).contains(&middle_y)
    })?;
    Some((
        x.min(area.right - side).max(area.left),
        y.min(area.bottom - side).max(area.top),
    ))
}

/// "Move the orb", from the tray. A second time puts it down where it is.
pub fn move_it<R: Runtime>(app: &AppHandle<R>) {
    let orb = app.state::<Orb>();
    let moving = orb.0.lock().is_ok_and(|now| now.moving);
    set_moving(app, &orb, !moving);
}

fn set_moving<R: Runtime>(app: &AppHandle<R>, orb: &Orb, moving: bool) {
    if let Ok(mut now) = orb.0.lock() {
        now.moving = moving;
        now.held = None;
        let_through(app, &mut now);
    }
    let _ = app.emit_to(LABEL, EVENT_MOVING, moving);
}

/// The pointer took hold of the orb.
#[tauri::command]
pub fn grab_orb<R: Runtime>(window: WebviewWindow<R>, orb: State<'_, Orb>) {
    let (Ok(pointer), Ok(corner)) = (window.cursor_position(), window.outer_position()) else {
        return;
    };
    if let Ok(mut now) = orb.0.lock() {
        if now.moving {
            now.held = Some((pointer.x as i32 - corner.x, pointer.y as i32 - corner.y));
        }
    }
}

/// The pointer moved while it held the orb.
#[tauri::command]
pub fn drag_orb<R: Runtime>(window: WebviewWindow<R>, orb: State<'_, Orb>) {
    let held = orb.0.lock().ok().and_then(|now| now.held);
    if let (Some((x, y)), Ok(pointer)) = (held, window.cursor_position()) {
        let to = PhysicalPosition::new(pointer.x as i32 - x, pointer.y as i32 - y);
        let _ = window.set_position(to);
    }
}

/// The pointer let go: that is where the orb lives now.
#[tauri::command]
pub fn drop_orb<R: Runtime>(app: AppHandle<R>, window: WebviewWindow<R>, orb: State<'_, Orb>) {
    set_moving(&app, &orb, false);
    if let Ok(corner) = window.outer_position() {
        let _ = app.emit_to("main", EVENT_MOVED, (corner.x, corner.y));
    }
}

/// Show Scout's own window, because its orb was clicked.
#[tauri::command]
pub fn open_scout<R: Runtime>(app: AppHandle<R>) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.show();
        let _ = window.unminimize();
        let _ = window.set_focus();
    }
}

#[cfg(test)]
mod tests {
    use super::{on_a_screen, Area};

    const LAPTOP: Area = Area {
        left: 0,
        top: 0,
        right: 1920,
        bottom: 1040,
    };
    const BESIDE: Area = Area {
        left: -2560,
        top: -200,
        right: 0,
        bottom: 1240,
    };

    #[test]
    fn a_place_on_a_screen_is_kept() {
        assert_eq!(on_a_screen((100, 90), 168, &[LAPTOP]), Some((100, 90)));
        assert_eq!(
            on_a_screen((-900, -150), 168, &[LAPTOP, BESIDE]),
            Some((-900, -150))
        );
    }

    #[test]
    fn a_place_over_the_edge_comes_back_onto_the_screen() {
        assert_eq!(on_a_screen((1800, 1000), 168, &[LAPTOP]), None);
        assert_eq!(on_a_screen((1800, 930), 168, &[LAPTOP]), Some((1752, 872)));
        assert_eq!(on_a_screen((-60, -60), 168, &[LAPTOP]), Some((0, 0)));
    }

    #[test]
    fn a_screen_that_is_not_there_any_more_has_no_place() {
        assert_eq!(on_a_screen((-900, 300), 168, &[LAPTOP]), None);
        assert_eq!(on_a_screen((i32::MAX, 0), 168, &[LAPTOP]), None);
        assert_eq!(on_a_screen((10, 10), 168, &[]), None);
    }
}

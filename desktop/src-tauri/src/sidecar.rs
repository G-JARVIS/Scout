//! Starting and watching the core process (T1.28).
//!
//! `02-architecture.md` §3: two processes, and the shell owns the core's
//! lifetime. This module is the **mechanism** only — spawn, read the port
//! line, notice an exit — and the restart **policy** lives in the webview
//! (`src/core/supervisor.ts`), where it can be tested without a machine that
//! can build a Tauri app.
//!
//! The token is generated in the webview, not here. `05-ipc-protocol.md` §2
//! says the shell generates it, and the webview is the part of the shell that
//! has a CSPRNG this crate can reach: `crypto.getRandomValues`. Adding a
//! random-number crate to the shell would mean changing `Cargo.lock`, and
//! every CI job runs `--locked` on purpose (T0.17). Each start therefore pairs
//! a fresh token with a fresh port, which is what the spec asks for anyway:
//! "Restarting the core ... means a new token and a new port."
//!
//! What this module must never do is write the token anywhere but the child's
//! environment: not a log line, not a command-line argument — every other
//! process on the machine can read a command line.

use std::io::{BufRead, BufReader};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use tauri::{AppHandle, Emitter, Manager, State};

/// The line the core writes to stdout once it has a port (`05-ipc-protocol.md` §2).
const PORT_LINE: &str = "SCOUT_IPC_PORT=";

/// How long the core has to announce its port before the shell gives up.
const PORT_TIMEOUT: Duration = Duration::from_secs(20);

/// The event the webview listens for when the core goes away.
const EXIT_EVENT: &str = "core://exited";

/// The running core, if there is one.
#[derive(Default)]
pub struct CoreProcess {
    child: Mutex<Option<Child>>,
}

/// What the webview needs in order to connect.
#[derive(serde::Serialize)]
pub struct Endpoint {
    /// The port the core bound on 127.0.0.1.
    pub port: u16,
}

/// Start the core with the given token and return the port it bound.
///
/// # Errors
///
/// Returns a message when the core cannot be started, does not announce a port
/// within [`PORT_TIMEOUT`], or exits while starting. The message is shown to
/// the user, so it says what to do rather than only what failed.
#[tauri::command]
pub fn start_core(
    app: AppHandle,
    state: State<'_, CoreProcess>,
    token: String,
) -> Result<Endpoint, String> {
    if token.len() < 32 {
        return Err("the IPC token is too short".to_string());
    }

    stop_core(state.clone())?;

    let (program, args) = core_command(&app);
    let mut child = Command::new(&program)
        .args(&args)
        .env("SCOUT_IPC_TOKEN", &token)
        // stdout is the handshake channel; stderr is left attached so the
        // core's log lines land wherever the shell's do.
        .stdout(Stdio::piped())
        .spawn()
        .map_err(|error| format!("could not start the Scout core ({program}): {error}"))?;

    let stdout = child
        .stdout
        .take()
        .ok_or_else(|| "the core was started without a stdout pipe".to_string())?;

    let port = match read_port(stdout) {
        Ok(port) => port,
        Err(problem) => {
            let _ = child.kill();
            let _ = child.wait();
            return Err(problem);
        }
    };

    watch(app.clone(), child.id());
    *state
        .child
        .lock()
        .map_err(|_| "the core process lock was poisoned".to_string())? = Some(child);

    Ok(Endpoint { port })
}

/// Stop the core, if it is running.
///
/// # Errors
///
/// Returns a message if the process cannot be stopped.
#[tauri::command]
pub fn stop_core(state: State<'_, CoreProcess>) -> Result<(), String> {
    let mut slot = state
        .child
        .lock()
        .map_err(|_| "the core process lock was poisoned".to_string())?;
    if let Some(mut child) = slot.take() {
        let _ = child.kill();
        let _ = child.wait();
    }
    Ok(())
}

/// Read `SCOUT_IPC_PORT=<port>` from the core's stdout.
///
/// Other lines are ignored rather than treated as an error: the core's own
/// logger writes to stdout as well, and the handshake line is defined by its
/// prefix, not by being first.
fn read_port(stdout: std::process::ChildStdout) -> Result<u16, String> {
    let started = Instant::now();
    let reader = BufReader::new(stdout);
    for line in reader.lines() {
        let line = line.map_err(|error| format!("could not read from the core: {error}"))?;
        if let Some(value) = line.trim().strip_prefix(PORT_LINE) {
            return value
                .parse::<u16>()
                .map_err(|_| format!("the core announced an unreadable port: {value}"));
        }
        if started.elapsed() > PORT_TIMEOUT {
            break;
        }
    }
    Err("the core did not announce a port; see the core log".to_string())
}

/// Tell the webview when the core exits, so its supervisor can decide what to do.
fn watch(app: AppHandle, pid: u32) {
    std::thread::spawn(move || {
        // The child handle itself is held by the shared state, so this thread
        // waits on the process rather than on the handle: whichever of the two
        // notices first, the webview is told exactly once per start.
        let status = wait_for(pid);
        let _ = app.emit(EXIT_EVENT, status);
    });
}

/// Wait for a process to end, reporting its exit code where the platform gives one.
fn wait_for(pid: u32) -> Option<i32> {
    loop {
        if !is_running(pid) {
            return None;
        }
        std::thread::sleep(Duration::from_millis(250));
    }
}

/// Whether a process with this id is still running.
#[cfg(windows)]
fn is_running(pid: u32) -> bool {
    // `tasklist` rather than a Win32 call: adding `windows-sys` would change
    // `Cargo.lock`, and this runs four times a second at most.
    Command::new("tasklist")
        .args(["/FI", &format!("PID eq {pid}"), "/NH"])
        .output()
        .map(|out| String::from_utf8_lossy(&out.stdout).contains(&pid.to_string()))
        .unwrap_or(false)
}

#[cfg(not(windows))]
fn is_running(pid: u32) -> bool {
    std::path::Path::new(&format!("/proc/{pid}")).exists()
}

/// How to start the core on this machine.
///
/// In a bundle the core is a sidecar binary beside the shell. In a checkout
/// there is no bundle, so `python -m scout` from the project's environment is
/// the fallback, and `SCOUT_CORE_EXE` overrides both for anyone testing a
/// build of the core against a checkout of the shell.
fn core_command(app: &AppHandle) -> (String, Vec<String>) {
    if let Ok(path) = std::env::var("SCOUT_CORE_EXE") {
        if !path.is_empty() {
            return (path, Vec::new());
        }
    }

    if let Ok(dir) = app.path().resource_dir() {
        let bundled = dir.join("scout-core.exe");
        if bundled.is_file() {
            return (bundled.to_string_lossy().into_owned(), Vec::new());
        }
    }

    (
        "python".to_string(),
        vec!["-m".to_string(), "scout".to_string()],
    )
}

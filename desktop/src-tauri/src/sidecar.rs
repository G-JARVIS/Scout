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

use std::io::{BufRead, BufReader, Write};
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
    /// Held while one start is under way, so that two cannot leave a core
    /// running that nothing remembers.
    starting: Mutex<()>,
}

impl CoreProcess {
    /// The core's process id, while there is one.
    pub fn id(&self) -> Option<u32> {
        self.child.lock().ok()?.as_ref().map(Child::id)
    }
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
// Off the window's thread: waiting there for the core to answer froze the
// window until it did, or until it died.
#[tauri::command(async)]
pub fn start_core(
    app: AppHandle,
    state: State<'_, CoreProcess>,
    token: String,
) -> Result<Endpoint, String> {
    if token.len() < 32 {
        return Err("the IPC token is too short".to_string());
    }

    let _one_at_a_time = state
        .starting
        .lock()
        .map_err(|_| "the core process lock was poisoned".to_string())?;
    stop_core(state.clone())?;

    let (program, args) = core_command(&app)?;
    let mut command = Command::new(&program);
    // Always set or cleared here, so that the core is told what the signed file
    // says and never what some other program left in the environment.
    match crate::remote::text(&app) {
        Some(config) => command.env(crate::remote::ENVIRONMENT, config),
        None => command.env_remove(crate::remote::ENVIRONMENT),
    };
    let mut child = command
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
/// In a bundle the core is a sidecar binary beside the shell. A development
/// build runs the checkout's own `python -m scout`, and `SCOUT_CORE_EXE` for
/// testing a built core against a checkout of the shell.
fn core_command(app: &AppHandle) -> Result<(String, Vec<String>), String> {
    // Two places, because an installed Scout and a locally bundled one put it
    // differently: `core/` is where the installer's resource mapping lands
    // PyInstaller's folder (T2.41), and the resource root is where a single
    // copied executable sits.
    let bundled = app.path().resource_dir().ok().and_then(|dir| {
        [
            dir.join("core").join("scout-core.exe"),
            dir.join("scout-core.exe"),
        ]
        .into_iter()
        .find(|candidate| candidate.is_file())
        .map(|found| found.to_string_lossy().into_owned())
    });
    let named = std::env::var("SCOUT_CORE_EXE").ok();
    choose_core(cfg!(debug_assertions), named, bundled, checkout_python())
}

/// The Python of this checkout's own environment, so that `tauri dev` needs
/// nothing on the search path.
#[cfg(debug_assertions)]
fn checkout_python() -> Option<String> {
    let python = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../../core/.venv/Scripts/python.exe");
    python
        .is_file()
        .then(|| python.to_string_lossy().into_owned())
}

/// Left out of a release build, path and all.
#[cfg(not(debug_assertions))]
fn checkout_python() -> Option<String> {
    None
}

/// Which core to start, given what was found.
///
/// Whatever is started is handed the token, and any key the user pastes. So an
/// installed Scout starts the core it was installed with or none at all: a
/// variable or a `python` on the search path is something another program can
/// put there.
fn choose_core(
    development: bool,
    named: Option<String>,
    bundled: Option<String>,
    python: Option<String>,
) -> Result<(String, Vec<String>), String> {
    if development {
        if let Some(path) = named.filter(|path| !path.is_empty()) {
            return Ok((path, Vec::new()));
        }
        // Never a packed core found beside a development build: one left over
        // from an earlier bundle would run old code in place of the checkout's.
        return Ok((
            python.unwrap_or_else(|| "python".to_string()),
            vec!["-m".to_string(), "scout".to_string()],
        ));
    }
    match bundled {
        Some(path) => Ok((path, Vec::new())),
        None => Err("part of Scout is missing. Install Scout again to repair it".to_string()),
    }
}

/// Store a provider key, through the core's own Credential Manager path (T2.41).
///
/// Onboarding's fourth step is "paste a free API key", and the key has to reach
/// Windows Credential Manager without going anywhere else. Three routes were
/// possible and two are wrong:
///
/// - **over IPC** — `05-ipc-protocol.md` §8: "Secrets are **never** sent over
///   IPC." A frame is JSON on a socket, and the shell logs frames.
/// - **as a command-line argument** — every other process on this machine can
///   read another process's command line.
/// - **on standard input**, which is what this does: the core is run as
///   `scout keys set <provider> --stdin`, the key is written to its stdin and
///   the pipe is closed.
///
/// So the key exists in this process for as long as it takes to write it, and
/// is stored by exactly the code `scout keys set` already uses. Nothing here
/// logs it, and the error messages carry the exit code, never the input.
///
/// # Errors
///
/// Returns a message when the core cannot be started, cannot be written to, or
/// exits non-zero. The message is shown in the wizard, so it says what to do.
#[tauri::command]
pub fn store_provider_key(app: AppHandle, provider: String, key: String) -> Result<(), String> {
    if key.trim().is_empty() {
        return Err("no key was entered".to_string());
    }
    let (program, mut args) = core_command(&app)?;
    args.extend(key_command("set", provider)?);
    args.push("--stdin".to_string());

    let mut child = Command::new(&program)
        .args(&args)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .map_err(|error| format!("could not run the Scout core ({program}): {error}"))?;

    let written = child
        .stdin
        .take()
        .ok_or_else(|| "the core was started without a stdin pipe".to_string())
        .and_then(|mut pipe| {
            // One line, then the pipe closes with `pipe` going out of scope --
            // which is what tells the core it has the whole key.
            writeln!(pipe, "{key}").map_err(|error| format!("could not send the key: {error}"))
        });
    drop(key);

    let status = child
        .wait()
        .map_err(|error| format!("the core did not finish: {error}"))?;
    written?;

    if status.success() {
        Ok(())
    } else {
        Err(format!(
            "the core could not store the key (exit {})",
            status.code().unwrap_or(-1)
        ))
    }
}

/// Remove a provider key from Credential Manager (F18 settings screen §4.6).
///
/// The core does it, for the reason it stores one: there is a single way in and
/// out. It is asked to look again afterwards with `setup.refresh`.
///
/// # Errors
///
/// Returns a message when the core cannot be started or exits non-zero.
#[tauri::command]
pub fn remove_provider_key(app: AppHandle, provider: String) -> Result<(), String> {
    let (program, mut args) = core_command(&app)?;
    args.extend(key_command("remove", provider)?);
    let done = Command::new(&program)
        .args(&args)
        .stdin(Stdio::null())
        .output()
        .map_err(|error| format!("could not run the Scout core ({program}): {error}"))?;
    if done.status.success() {
        Ok(())
    } else {
        Err(format!(
            "the core could not remove the key (exit {})",
            done.status.code().unwrap_or(-1)
        ))
    }
}

/// The arguments for `scout keys`, once the provider is certain to be a name.
///
/// It is the one part that comes from the webview and becomes an argument, so it
/// is checked rather than trusted.
fn key_command(action: &str, provider: String) -> Result<[String; 3], String> {
    let named = !provider.is_empty()
        && provider
            .chars()
            .all(|character| character.is_ascii_lowercase() || character == '_');
    if named {
        Ok(["keys".to_string(), action.to_string(), provider])
    } else {
        Err(format!("{provider} is not a provider name"))
    }
}

#[cfg(test)]
mod tests {
    use super::{choose_core, key_command};

    #[test]
    fn only_a_provider_s_name_becomes_an_argument() {
        assert_eq!(
            key_command("remove", "openai_compat".to_string()),
            Ok(["keys", "remove", "openai_compat"].map(String::from))
        );
        for odd in ["", "--stdin", "groq --stdin", "Groq", "..\\groq", "groq\n"] {
            assert!(key_command("remove", odd.to_string()).is_err(), "{odd:?}");
        }
    }

    fn some(path: &str) -> Option<String> {
        Some(path.to_string())
    }

    #[test]
    fn an_installed_scout_starts_only_the_core_it_came_with() {
        let chosen = choose_core(
            false,
            some("planted.exe"),
            some("scout-core.exe"),
            some("p.exe"),
        );
        assert_eq!(chosen, Ok(("scout-core.exe".to_string(), Vec::new())));

        assert!(choose_core(false, some("planted.exe"), None, some("p.exe")).is_err());
        assert!(choose_core(false, None, None, None).is_err());
    }

    #[test]
    fn a_checkout_may_name_another_or_use_python() {
        let chosen = choose_core(true, some("mine.exe"), some("scout-core.exe"), None);
        assert_eq!(chosen, Ok(("mine.exe".to_string(), Vec::new())));

        let (program, _) = choose_core(true, some(""), None, None).expect("a checkout has python");
        assert_eq!(program, "python");
    }

    #[test]
    fn a_checkout_is_not_run_by_a_packed_core_left_in_the_build_folder() {
        let (program, args) = choose_core(true, None, some("scout-core.exe"), some("venv.exe"))
            .expect("a checkout has python");
        assert_eq!(program, "venv.exe");
        assert_eq!(args, ["-m", "scout"]);
    }
}

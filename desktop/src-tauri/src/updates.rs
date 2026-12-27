//! Finding a new version, and installing it once the user has agreed (T3.18).
//!
//! `07-quality.md` §8: look at launch and every six hours, check the signature
//! before anything is installed, and install only after the user agrees. Looking is
//! done here and by itself. Downloading and installing happen only in the two
//! commands at the bottom, which only the Install button calls.
//!
//! Three things stand between a stranger and this computer. The installer has to be
//! signed with Scout's key. The version it was signed *as* has to be the version
//! that was offered (`requireSignedVersion` in `tauri.conf.json`), so an old
//! installer cannot be passed off as a new one. And it has to be newer than this
//! one: Scout never goes back.

use std::sync::Mutex;
use std::time::{Duration, SystemTime};

use semver::Version;
use tauri::{AppHandle, Emitter, Manager, Runtime, State, Url};
use tauri_plugin_updater::{Error, Update, UpdaterExt};

use crate::signed::UPDATE_KEY;
use crate::{remote, sidecar};

/// Where the manifests and the remote config are published.
const SITE: &str = "https://g-jarvis.github.io/Scout";

const EVERY: Duration = Duration::from_secs(6 * 60 * 60);

/// How often to see whether it is time. Short, because a laptop that slept through
/// the night has to notice by the clock and not by having waited.
const LOOK_AT_THE_CLOCK: Duration = Duration::from_secs(5 * 60);

const CHECK_TIMEOUT: Duration = Duration::from_secs(30);

/// The event that says the notice may have changed.
const EVENT: &str = "scout://update";

/// What is known about the next version.
#[derive(Default)]
pub struct Updates {
    found: Mutex<Option<Update>>,
    /// Downloaded and checked, for the version the user agreed to.
    ready: Mutex<Option<(Update, Vec<u8>)>>,
}

/// What the notice says.
#[derive(serde::Serialize, Debug, PartialEq)]
pub struct Status {
    current: String,
    /// The version on offer, or None when there is none.
    version: Option<String>,
    notes: Option<String>,
    /// This version is older than the oldest one supported.
    too_old: bool,
}

/// The user's `config.toml`, or nothing before there is one.
pub fn config_text<R: Runtime>(app: &AppHandle<R>) -> Option<String> {
    let folder = app.path().config_dir().ok()?;
    std::fs::read_to_string(folder.join("Scout").join("config.toml")).ok()
}

/// Which releases to look at, from the user's `config.toml`.
fn channel(config: &str) -> &'static str {
    let chosen = config
        .parse::<toml::Table>()
        .ok()
        .and_then(|table| Some(table.get("update_channel")?.as_str()? == "beta"));
    if chosen == Some(true) {
        "beta"
    } else {
        "stable"
    }
}

/// Whether it is time to look. A clock that was put back counts as time.
fn due(last: Option<SystemTime>, now: SystemTime) -> bool {
    last.is_none_or(|last| {
        now.duration_since(last)
            .map_or(true, |since| since >= EVERY)
    })
}

fn too_old(current: &Version, minimum: Option<&Version>) -> bool {
    minimum.is_some_and(|minimum| current < minimum)
}

/// Look now, and every six hours, for as long as Scout runs.
///
/// Not in a development build, which is nobody's installed version.
pub fn watch<R: Runtime>(app: AppHandle<R>) {
    if cfg!(debug_assertions) {
        return;
    }
    std::thread::spawn(move || {
        let mut last = None;
        loop {
            let now = SystemTime::now();
            if due(last, now) {
                last = Some(now);
                tauri::async_runtime::block_on(look(&app));
            }
            std::thread::sleep(LOOK_AT_THE_CLOCK);
        }
    });
}

async fn look<R: Runtime>(app: &AppHandle<R>) {
    remote::refresh(app, SITE).await;

    let config = config_text(app).unwrap_or_default();
    if !UPDATE_KEY.trim().is_empty() {
        match find(app, UPDATE_KEY, SITE, channel(&config)).await {
            Ok(found) => {
                if let Ok(mut slot) = app.state::<Updates>().found.lock() {
                    *slot = found;
                }
            }
            // Quietly: there is another try in six hours, and a laptop with no
            // network is not something to be told about.
            Err(error) => eprintln!("scout: could not look for an update: {error}"),
        }
    }
    let _ = app.emit(EVENT, ());
}

/// Ask one channel for a version newer than this one.
async fn find<R: Runtime>(
    app: &AppHandle<R>,
    key: &str,
    site: &str,
    channel: &str,
) -> Result<Option<Update>, Error> {
    let manifest = Url::parse(&format!("{site}/updates/{channel}.json"))?;
    app.updater_builder()
        .pubkey(key.trim())
        .endpoints(vec![manifest])?
        .timeout(CHECK_TIMEOUT)
        .build()?
        .check()
        .await
}

/// Fetch the installer and check it. Nothing is kept unless it passes.
async fn fetch(mut update: Update) -> Result<(Update, Vec<u8>), String> {
    // The check had half a minute. The installer is a hundred megabytes and more.
    update.timeout = None;
    match update.download(|_, _| {}, || {}).await {
        Ok(bytes) => Ok((update, bytes)),
        Err(Error::Network(_) | Error::Reqwest(_)) => {
            Err("The update could not be downloaded. Scout will offer it again later.".to_string())
        }
        Err(error) => {
            eprintln!("scout: the update was refused: {error}");
            Err("That update did not come from Scout, so it was not installed.".to_string())
        }
    }
}

/// What to show, if anything.
#[tauri::command]
pub fn update_status(app: AppHandle, state: State<'_, Updates>) -> Status {
    let current = &app.package_info().version;
    let found = state.found.lock().ok().and_then(|slot| slot.clone());
    Status {
        current: current.to_string(),
        version: found.as_ref().map(|update| update.version.clone()),
        notes: found.and_then(|update| update.body),
        too_old: too_old(current, remote::minimum(&app).as_ref()),
    }
}

/// The user pressed Install: fetch that version and check it.
///
/// # Errors
///
/// Returns a message for the user when it is no longer the one on offer, could not
/// be fetched, or was not signed by Scout.
#[tauri::command]
pub async fn download_update(state: State<'_, Updates>, version: String) -> Result<(), String> {
    let found = state.found.lock().ok().and_then(|slot| slot.clone());
    // The version the user read is the one they agreed to.
    let update = found
        .filter(|update| update.version == version)
        .ok_or_else(|| "A different version is on offer now. Please look again.".to_string())?;
    let checked = fetch(update).await?;
    if let Ok(mut slot) = state.ready.lock() {
        *slot = Some(checked);
    }
    Ok(())
}

/// Install what was downloaded. Scout closes, and the installer opens it again.
///
/// The webview has stopped the core by now. It is stopped here too, because Windows
/// will not replace a file that is running.
///
/// # Errors
///
/// Returns a message for the user when the installer could not be started.
#[tauri::command]
pub fn install_update(
    core: State<'_, sidecar::CoreProcess>,
    state: State<'_, Updates>,
) -> Result<(), String> {
    let ready = state.ready.lock().ok().and_then(|mut slot| slot.take());
    let (update, bytes) = ready.ok_or_else(|| "There is no update to install.".to_string())?;
    if cfg!(debug_assertions) {
        return Err("A development build does not install updates.".to_string());
    }
    sidecar::stop_core(core)?;
    // Checks the signature once more, on the bytes it is about to run.
    update.install(bytes).map_err(|error| {
        eprintln!("scout: the update could not be installed: {error}");
        "The update could not be installed. Scout is still the version it was.".to_string()
    })
}

#[cfg(test)]
mod tests {
    use super::{channel, due, fetch, find, too_old, EVERY};
    use crate::signed::testing::Signer;
    use semver::Version;
    use std::io::{BufRead, BufReader, Write};
    use std::net::TcpListener;
    use std::time::{Duration, SystemTime};
    use tauri::test::{mock_builder, mock_context, noop_assets, MockRuntime};

    #[test]
    fn the_channel_is_stable_unless_the_user_chose_beta() {
        assert_eq!(channel("update_channel = \"beta\""), "beta");
        for config in [
            "",
            "update_channel = \"stable\"",
            "update_channel = \"../beta\"",
            "update_channel = 1",
            "not toml at all",
        ] {
            assert_eq!(channel(config), "stable", "{config}");
        }
    }

    #[test]
    fn it_looks_at_launch_and_every_six_hours_by_the_clock() {
        let start = SystemTime::UNIX_EPOCH + Duration::from_secs(1_000_000);
        assert!(due(None, start));
        assert!(!due(Some(start), start + EVERY - Duration::from_secs(1)));
        assert!(due(Some(start), start + EVERY));
        assert!(due(Some(start), start - Duration::from_secs(60)));
    }

    #[test]
    fn a_version_is_too_old_only_below_the_one_named() {
        let current = Version::new(0, 3, 0);
        assert!(!too_old(&current, None));
        assert!(!too_old(&current, Some(&Version::new(0, 3, 0))));
        assert!(too_old(&current, Some(&Version::new(0, 3, 1))));
    }

    /// A release on this computer: one manifest and one installer.
    struct Site {
        address: String,
    }

    impl Site {
        fn new(version: &str, installer: &'static [u8], signature: &str) -> Self {
            let listener = TcpListener::bind("127.0.0.1:0").expect("a port");
            let address = format!("http://{}", listener.local_addr().expect("an address"));
            let manifest = serde_json::json!({
                "version": version,
                "notes": "Better",
                "platforms": { "windows-x86_64": {
                    "url": format!("{address}/setup.exe"), "signature": signature
                }}
            })
            .to_string();
            std::thread::spawn(move || {
                for stream in listener.incoming() {
                    let Ok(mut stream) = stream else { return };
                    let mut asked = String::new();
                    let mut reader = BufReader::new(&stream);
                    let _ = reader.read_line(&mut asked);
                    let mut line = String::new();
                    while reader.read_line(&mut line).is_ok_and(|read| read > 2) {
                        line.clear();
                    }
                    let body = if asked.contains("/updates/stable.json") {
                        manifest.as_bytes()
                    } else {
                        installer
                    };
                    let _ = write!(
                        stream,
                        "HTTP/1.1 200 OK\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
                        body.len()
                    );
                    let _ = stream.write_all(body);
                }
            });
            Self { address }
        }
    }

    /// Scout 0.3.0, with the settings it ships with.
    fn scout() -> tauri::App<MockRuntime> {
        let conf: serde_json::Value =
            serde_json::from_str(include_str!("../tauri.conf.json")).expect("the config");
        let mut context = mock_context(noop_assets());
        context.config_mut().version = Some("0.3.0".to_string());
        context.package_info_mut().version = Version::new(0, 3, 0);
        context
            .config_mut()
            .plugins
            .0
            .insert("updater".to_string(), conf["plugins"]["updater"].clone());
        mock_builder()
            .plugin(tauri_plugin_updater::Builder::new().build())
            .build(context)
            .expect("an app")
    }

    const INSTALLER: &[u8] = b"a new installer";

    fn offered(site: &Site, key: &str) -> Option<tauri_plugin_updater::Update> {
        let app = scout();
        tauri::async_runtime::block_on(find(app.handle(), key, &site.address, "stable"))
            .expect("a manifest")
    }

    fn taken(site: &Site, key: &str) -> Result<Vec<u8>, String> {
        let update = offered(site, key).expect("an offer");
        tauri::async_runtime::block_on(fetch(update)).map(|(_, bytes)| bytes)
    }

    #[test]
    fn a_newer_version_signed_by_scout_is_fetched() {
        let ours = Signer::new();
        let signature = ours.sign(INSTALLER, "timestamp:1\tfile:setup.exe\tversion:0.3.1");
        let site = Site::new("0.3.1", INSTALLER, &signature);

        assert_eq!(taken(&site, &ours.public()), Ok(INSTALLER.to_vec()));
    }

    #[test]
    fn an_installer_signed_by_somebody_else_is_refused() {
        let signature = Signer::new().sign(INSTALLER, "version:0.3.1");
        let site = Site::new("0.3.1", INSTALLER, &signature);

        assert!(taken(&site, &Signer::new().public()).is_err());
    }

    #[test]
    fn an_installer_that_was_changed_is_refused() {
        let ours = Signer::new();
        let signature = ours.sign(b"the one that was built", "version:0.3.1");
        let site = Site::new("0.3.1", INSTALLER, &signature);

        assert!(taken(&site, &ours.public()).is_err());
    }

    #[test]
    fn an_old_installer_under_a_new_number_is_refused() {
        let ours = Signer::new();
        for comment in ["timestamp:1\tfile:setup.exe\tversion:0.2.0", "no version"] {
            let site = Site::new("0.3.1", INSTALLER, &ours.sign(INSTALLER, comment));

            assert!(taken(&site, &ours.public()).is_err(), "{comment}");
        }
    }

    #[test]
    fn scout_never_goes_back() {
        let ours = Signer::new();
        for version in ["0.2.9", "0.3.0"] {
            let signature = ours.sign(INSTALLER, &format!("version:{version}"));
            let site = Site::new(version, INSTALLER, &signature);

            assert!(offered(&site, &ours.public()).is_none(), "{version}");
        }
    }
}

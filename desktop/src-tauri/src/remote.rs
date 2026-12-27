//! The signed file on the website (`07-quality.md` §9, T3.19).
//!
//! It can switch off something that shipped, or say that a version is too old. It
//! is fetched and checked here and acted on in the core, which gets the text at
//! start-up through its environment and afterwards in a frame. What the core will
//! take from it is in `scout/remote.py`.
//!
//! Whatever goes wrong, Scout carries on with the last copy that was in order, or
//! with none: everything that shipped is on.

use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::time::Duration;

use semver::Version;
use tauri::{AppHandle, Emitter, Manager, Runtime, State};

use crate::signed::{is_signed, CONFIG_KEY};

/// Where the core looks for it when it starts.
pub const ENVIRONMENT: &str = "SCOUT_REMOTE_CONFIG";

/// The event that carries a new text to the webview, which passes it to the core.
const EVENT: &str = "scout://remote-config";

/// As much as the core will read.
const MOST_BYTES: usize = 16_000;

const TIMEOUT: Duration = Duration::from_secs(20);

/// A text that was signed, and the two things in it the shell needs.
#[derive(Clone, Debug, PartialEq)]
pub struct Config {
    text: String,
    serial: u64,
    minimum: Option<Version>,
}

#[derive(serde::Deserialize)]
struct Fields {
    serial: u64,
    minimum_version: Option<Version>,
}

/// The copy in use, if there is one.
#[derive(Default)]
pub struct Remote(Mutex<Option<Config>>);

/// Read a text, if it is signed and makes sense.
fn read(text: &[u8], signature: &str, key: &str) -> Option<Config> {
    if text.len() > MOST_BYTES || !is_signed(text, signature, key) {
        return None;
    }
    let text = std::str::from_utf8(text).ok()?;
    let fields: Fields = serde_json::from_str(text).ok()?;
    Some(Config {
        text: text.to_string(),
        serial: fields.serial,
        minimum: fields.minimum_version,
    })
}

/// Whether `new` may take the place of `held`.
///
/// An old copy is still properly signed, so somebody who could serve one could
/// bring back a plugin that was switched off for a reason. The number has to rise.
fn replaces(held: Option<&Config>, new: &Config) -> bool {
    held.is_none_or(|held| new.serial > held.serial)
}

/// The text to give the core, if there is one.
pub fn text<R: Runtime>(app: &AppHandle<R>) -> Option<String> {
    held(app).map(|config| config.text)
}

/// The oldest version that is still supported, if one was named.
pub fn minimum<R: Runtime>(app: &AppHandle<R>) -> Option<Version> {
    held(app).and_then(|config| config.minimum)
}

fn held<R: Runtime>(app: &AppHandle<R>) -> Option<Config> {
    app.state::<Remote>().0.lock().ok()?.clone()
}

/// For a webview that has just connected to a core, in case the file changed
/// between that core starting and its first frame.
#[tauri::command]
pub fn remote_config(state: State<'_, Remote>) -> Option<String> {
    Some(state.0.lock().ok()?.as_ref()?.text.clone())
}

fn folder<R: Runtime>(app: &AppHandle<R>) -> Option<PathBuf> {
    Some(
        app.path()
            .local_data_dir()
            .ok()?
            .join("Scout")
            .join("remote"),
    )
}

/// The copy kept from last time, checked again: the folder is the user's, and so is
/// anything else that runs as them.
fn kept(folder: &Path, key: &str) -> Option<Config> {
    let text = std::fs::read(folder.join("remote.json")).ok()?;
    let signature = std::fs::read_to_string(folder.join("remote.json.sig")).ok()?;
    read(&text, &signature, key)
}

fn keep(folder: &Path, text: &str, signature: &str) -> std::io::Result<()> {
    std::fs::create_dir_all(folder)?;
    std::fs::write(folder.join("remote.json"), text)?;
    std::fs::write(folder.join("remote.json.sig"), signature)
}

/// Take up the copy from last time, before the core is started.
pub fn load<R: Runtime>(app: &AppHandle<R>) {
    let found = folder(app).and_then(|folder| kept(&folder, CONFIG_KEY));
    if let Ok(mut slot) = app.state::<Remote>().0.lock() {
        *slot = found;
    }
}

/// Fetch the file, and use it if it is signed and newer than the one in use.
pub async fn refresh<R: Runtime>(app: &AppHandle<R>, site: &str) {
    let Some((text, signature)) = fetch(site).await else {
        return;
    };
    let Some(new) = read(&text, &signature, CONFIG_KEY) else {
        eprintln!("scout: the remote config was not usable, so it was left alone");
        return;
    };
    {
        let state = app.state::<Remote>();
        let Ok(mut slot) = state.0.lock() else {
            return;
        };
        if !replaces(slot.as_ref(), &new) {
            return;
        }
        *slot = Some(new.clone());
    }
    if let Some(folder) = folder(app) {
        if let Err(error) = keep(&folder, &new.text, &signature) {
            eprintln!("scout: the remote config could not be kept: {error}");
        }
    }
    let _ = app.emit(EVENT, new.text);
}

async fn fetch(site: &str) -> Option<(Vec<u8>, String)> {
    let client = reqwest::Client::builder().timeout(TIMEOUT).build().ok()?;
    let text = get(&client, &format!("{site}/remote.json")).await?;
    let signature = get(&client, &format!("{site}/remote.json.sig")).await?;
    Some((text, String::from_utf8(signature).ok()?))
}

/// One small file, given up on as soon as it is too long to be the right one.
async fn get(client: &reqwest::Client, url: &str) -> Option<Vec<u8>> {
    let mut response = client.get(url).send().await.ok()?;
    if !response.status().is_success() {
        return None;
    }
    let mut body = Vec::new();
    while let Some(chunk) = response.chunk().await.ok()? {
        body.extend_from_slice(&chunk);
        if body.len() > MOST_BYTES {
            return None;
        }
    }
    Some(body)
}

#[cfg(test)]
mod tests {
    use super::{keep, kept, read, replaces, Config, MOST_BYTES};
    use crate::signed::testing::Signer;

    fn config(serial: u64) -> Config {
        Config {
            text: String::new(),
            serial,
            minimum: None,
        }
    }

    #[test]
    fn a_file_is_used_only_as_it_was_signed() {
        let ours = Signer::new();
        let text = br#"{"serial": 3, "minimum_version": "0.3.0"}"#;
        let signature = ours.sign(text, "");

        let found = read(text, &signature, &ours.public()).expect("signed");
        assert_eq!(found.serial, 3);
        assert_eq!(found.minimum, Some(semver::Version::new(0, 3, 0)));

        let changed = br#"{"serial": 3, "minimum_version": "9.3.0"}"#;
        assert_eq!(read(changed, &signature, &ours.public()), None);
        assert_eq!(read(text, &signature, &Signer::new().public()), None);
        assert_eq!(read(text, &signature, ""), None, "no key yet");
    }

    #[test]
    fn a_signed_file_still_has_to_make_sense() {
        let ours = Signer::new();
        let long = format!(r#"{{"serial": 1, "note": "{}"}}"#, "x".repeat(MOST_BYTES));
        for text in ["", "{}", r#"{"serial": -1}"#, long.as_str()] {
            let signature = ours.sign(text.as_bytes(), "");
            assert_eq!(read(text.as_bytes(), &signature, &ours.public()), None);
        }
    }

    #[test]
    fn an_older_file_does_not_come_back() {
        assert!(replaces(None, &config(1)));
        assert!(replaces(Some(&config(1)), &config(2)));
        assert!(!replaces(Some(&config(2)), &config(2)));
        assert!(!replaces(Some(&config(2)), &config(1)));
    }

    #[test]
    fn the_copy_on_disk_is_checked_again() {
        let ours = Signer::new();
        let folder = std::env::temp_dir().join(format!("scout-remote-{}", std::process::id()));
        let text = r#"{"serial": 1}"#;
        keep(&folder, text, &ours.sign(text.as_bytes(), "")).expect("written");
        assert!(kept(&folder, &ours.public()).is_some());

        std::fs::write(folder.join("remote.json"), r#"{"serial": 9}"#).expect("written");
        let after = kept(&folder, &ours.public());
        std::fs::remove_dir_all(&folder).expect("removed");
        assert_eq!(after, None);
    }
}

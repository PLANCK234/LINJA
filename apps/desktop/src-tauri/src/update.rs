//! New versions (REQUIREMENTS §9.1, ARCHITECTURE §14.1): the shell looks for them, and
//! downloads and installs one when the student asks. The pages only show what the shell
//! told the backend; nothing is installed without a click.

use std::{
    sync::{
        Mutex,
        atomic::{AtomicBool, Ordering},
    },
    thread,
    time::Duration,
};

use serde_json::{Value, json};
use tauri::{AppHandle, Manager, Url};
use tauri_plugin_updater::{Update, UpdaterExt};

use crate::{Shell, local_http};

/// `owner/name` on GitHub, given when a release is built. Other builds never look.
const REPO: Option<&str> = option_env!("LINJA_REPO");
/// More places to look, separated by commas (a mirror), asked before GitHub.
const MIRRORS: Option<&str> = option_env!("LINJA_UPDATE_ENDPOINTS");
const EVERY: Duration = Duration::from_secs(6 * 60 * 60);

#[derive(Default)]
pub struct Updates {
    found: Mutex<Option<Update>>,
    busy: AtomicBool,
}

fn endpoints(repo: Option<&str>, mirrors: Option<&str>) -> Vec<Url> {
    let github =
        repo.map(|r| format!("https://github.com/{r}/releases/latest/download/latest.json"));
    mirrors
        .unwrap_or_default()
        .split(',')
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty())
        .chain(github)
        .filter_map(|s| s.parse().ok())
        .collect()
}

/// A Linux package is replaced by its package manager; only the AppImage replaces itself.
fn replaces_itself(os: &str, appimage: bool) -> bool {
    os != "linux" || appimage
}

fn can_install() -> bool {
    replaces_itself(std::env::consts::OS, std::env::var_os("APPIMAGE").is_some())
}

/// Tell the backend what is known, for the pages to show.
fn report(app: &AppHandle, state: &str, more: Value) {
    let Some(ep) = app.state::<Shell>().supervisor.endpoint() else {
        return;
    };
    let mut body = json!({
        "state": state,
        "current": app.package_info().version.to_string(),
        "repo": REPO.unwrap_or_default(),
        "can_install": can_install(),
    });
    if let (Some(body), Some(more)) = (body.as_object_mut(), more.as_object()) {
        body.extend(more.clone());
    }
    let _ = local_http::post(
        &ep,
        "/api/system/update",
        &body.to_string(),
        Duration::from_secs(5),
    );
}

fn wants_checks(app: &AppHandle) -> bool {
    let Some(ep) = app.state::<Shell>().supervisor.endpoint() else {
        return false;
    };
    match local_http::get(&ep, "/api/settings") {
        Ok((200, body)) => serde_json::from_str::<Value>(&body)
            .is_ok_and(|v| v["updates"]["auto"].as_bool().unwrap_or(false)),
        _ => false,
    }
}

/// Look now and then, if the student left that on.
pub fn watch(app: AppHandle) {
    thread::spawn(move || {
        if endpoints(REPO, MIRRORS).is_empty() {
            report(&app, "unsupported", json!({})); // a development build
            return;
        }
        report(&app, "idle", json!({}));
        thread::sleep(Duration::from_secs(20)); // the start of LINJA comes first
        loop {
            if wants_checks(&app) {
                check(app.clone(), false);
            }
            thread::sleep(EVERY);
        }
    });
}

/// `asked`: the student pressed the button, so a failure is worth a sentence.
pub fn check(app: AppHandle, asked: bool) {
    let urls = endpoints(REPO, MIRRORS);
    if urls.is_empty() || app.state::<Updates>().busy.swap(true, Ordering::SeqCst) {
        return;
    }
    tauri::async_runtime::spawn(async move {
        if asked {
            report(&app, "checking", json!({}));
        }
        let result = async {
            app.updater_builder()
                .endpoints(urls)?
                .timeout(Duration::from_secs(30))
                .build()?
                .check()
                .await
        }
        .await;
        match result {
            Ok(Some(update)) => {
                report(
                    &app,
                    "available",
                    json!({"version": update.version, "notes": update.body}),
                );
                *app.state::<Updates>().found.lock().unwrap() = Some(update);
            }
            Ok(None) => report(&app, "latest", json!({})),
            Err(err) if asked => report(&app, "failed", json!({"error": err.to_string()})),
            Err(err) => eprintln!("[linja] update check: {err}"), // offline, usually
        }
        app.state::<Updates>().busy.store(false, Ordering::SeqCst);
    });
}

/// Download, verify, install, start again.
pub fn install(app: AppHandle) {
    if !can_install() {
        return;
    }
    let Some(update) = app.state::<Updates>().found.lock().unwrap().clone() else {
        return check(app, true); // nothing found yet (the shell was restarted in between)
    };
    if app.state::<Updates>().busy.swap(true, Ordering::SeqCst) {
        return;
    }
    tauri::async_runtime::spawn(async move {
        let known = json!({"version": update.version, "notes": update.body});
        let telling = app.clone();
        let version = known.clone();
        let (mut got, mut told) = (0u64, 0u64);
        let downloaded = update
            .download(
                move |chunk, total| {
                    got += chunk as u64;
                    let percent = total.map_or(0, |t| got * 100 / t.max(1));
                    if percent > told {
                        told = percent;
                        let mut more = version.clone();
                        more["percent"] = percent.into();
                        report(&telling, "downloading", more);
                    }
                },
                || {},
            )
            .await;
        let bytes = match downloaded {
            Ok(bytes) => bytes, // and its signature is right, or this would be an error
            Err(err) => return fail(&app, known, &err.to_string()),
        };
        report(&app, "installing", known.clone());
        // The backend must be gone first: its program files are about to be replaced.
        app.state::<Shell>().supervisor.shutdown();
        match update.install(bytes) {
            // Not reached on Windows: its installer ends this program and starts the new one.
            Ok(()) => {
                app.state::<Shell>().release_instance();
                app.restart();
            }
            Err(err) => {
                let app2 = app.clone();
                let text = err.to_string();
                thread::spawn(move || {
                    app2.state::<Shell>().start_backend(&app2);
                    fail(&app2, known, &text);
                });
            }
        }
    });
}

fn fail(app: &AppHandle, mut more: Value, error: &str) {
    more["error"] = error.into();
    report(app, "failed", more);
    app.state::<Updates>().busy.store(false, Ordering::SeqCst);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn where_to_look() {
        assert!(endpoints(None, None).is_empty());
        let one = endpoints(Some("owner/linja"), None);
        assert_eq!(
            one[0].as_str(),
            "https://github.com/owner/linja/releases/latest/download/latest.json"
        );
        let two = endpoints(Some("o/l"), Some("https://mirror.example/latest.json, "));
        assert_eq!(two.len(), 2);
        assert_eq!(two[0].host_str(), Some("mirror.example"));
    }

    #[test]
    fn a_linux_package_is_left_to_its_manager() {
        assert!(replaces_itself("windows", false) && replaces_itself("macos", false));
        assert!(replaces_itself("linux", true) && !replaces_itself("linux", false));
    }
}

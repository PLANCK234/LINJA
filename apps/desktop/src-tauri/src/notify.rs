//! System notifications and the background watchers (events, wake from sleep).
//!
//! DESIGN.md §9: every pet notification also reaches the system notification centre.
//! What to say is decided by the backend (/api/pet); the shell only relays it.

use std::{
    sync::atomic::Ordering,
    thread,
    time::{Duration, Instant, SystemTime},
};

use tauri::{AppHandle, Manager};
use tauri_plugin_notification::NotificationExt;

use crate::{
    Shell, local_http,
    support::{load_language, t},
    windows,
};

pub fn send(app: &AppHandle, body: &str) {
    let _ = app
        .notification()
        .builder()
        .title(t("app.name"))
        .body(body)
        .show();
}

const INTERESTING: &[&str] = &[
    "state_changed",
    "todo_added",
    "run_finished",
    "submission_status",
    "urgent_notification",
    "deadline_reminder",
    "assignment_discovered",
];

/// Follow /api/events; after relevant events ask /api/pet what to say, and notify when
/// the bubble text changes. Reconnects (with the current token) if the stream drops.
pub fn watch_events(app: AppHandle) {
    thread::spawn(move || {
        let mut last_text = String::new();
        loop {
            let Some(ep) = app.state::<Shell>().supervisor.endpoint() else {
                thread::sleep(Duration::from_secs(3));
                continue;
            };
            let result = local_http::stream_events(
                &ep,
                "/api/events?after=-1",
                |kind, _data| {
                    if kind == "pet_visibility" {
                        // The home page's switch or the pet's menu (DESIGN 首页, 2026-11-27).
                        let visible = crate::pet_visible_setting(&app);
                        if visible != app.state::<Shell>().pet_visible.load(Ordering::SeqCst) {
                            let app = app.clone();
                            thread::spawn(move || crate::set_pet_visible(&app, visible));
                        }
                        return;
                    }
                    if kind == "canvas_session_lost" {
                        let app = app.clone();
                        thread::spawn(move || windows::renew_canvas(&app));
                        return;
                    }
                    let reworded = kind == "language_changed";
                    if reworded {
                        load_language();
                        crate::refresh_menu(&app);
                    } else if !INTERESTING.contains(&kind) {
                        return;
                    }
                    let focus = app.state::<Shell>().focus.load(Ordering::SeqCst);
                    let path = if focus {
                        "/api/pet?focus=true"
                    } else {
                        "/api/pet"
                    };
                    if let Ok((200, body)) = local_http::get(&ep, path) {
                        let pet: serde_json::Value =
                            serde_json::from_str(&body).unwrap_or_default();
                        if let Some(text) = pet["bubble"]["text"].as_str()
                            && text != last_text
                        {
                            last_text = text.to_string();
                            // The same message in the other language is not news.
                            if !reworded {
                                send(&app, text);
                            }
                        }
                    }
                },
                || true,
            );
            if result.is_err() {
                thread::sleep(Duration::from_secs(3));
            }
        }
    });
}

/// ARCHITECTURE §11, §14: tell the backend as soon as the computer wakes, so missed
/// deadline nodes are handled immediately. A jump in wall-clock time between two
/// checks means the machine was asleep.
pub fn watch_wake(app: AppHandle) {
    thread::spawn(move || {
        let tick = Duration::from_secs(30);
        let mut last = SystemTime::now();
        // A session lost before this started, or that could not be renewed the last time.
        let mut renew_at = Instant::now() + tick;
        loop {
            thread::sleep(tick);
            if Instant::now() >= renew_at {
                renew_at = Instant::now() + Duration::from_secs(6 * 3600);
                if windows::canvas_lost(&app) {
                    windows::renew_canvas(&app);
                }
            }
            let now = SystemTime::now();
            let gap = now.duration_since(last).unwrap_or_default();
            last = now;
            if gap > tick + Duration::from_secs(90)
                && let Some(ep) = app.state::<Shell>().supervisor.endpoint()
            {
                let _ = local_http::post(&ep, "/api/system/wake", "{}", Duration::from_secs(60));
                renew_at = Instant::now() + tick;
            }
        }
    });
}

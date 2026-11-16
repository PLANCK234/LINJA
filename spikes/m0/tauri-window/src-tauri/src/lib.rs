//! ROADMAP M0 item 4 spike: inside a LINJA-owned Tauri window, can the student log in
//! to the school's Canvas (SSO included), and can LINJA then read page content and the
//! session cookies (HttpOnly included) and call the API with that session?
//!
//! APIs used (tauri 2.12.6, checked on docs.rs): `WebviewWindowBuilder::on_page_load`,
//! `eval_with_callback` (returns the script's value as JSON, so the remote page needs
//! no IPC capability), and `cookies_for_url`, documented to include HTTP-only cookies.
//! Cookies are read from a separate thread because the docs warn of deadlocks on
//! Windows when called from synchronous handlers.
//!
//! Privacy: the school URL comes from LINJA_CANVAS_URL, never from code. Only cookie
//! names, flags and value lengths are printed, never values (AGENTS.md rule 9).

use std::{
    collections::BTreeSet,
    sync::{
        atomic::{AtomicBool, Ordering},
        Arc,
    },
    thread,
    time::Duration,
};

use tauri::{webview::PageLoadEvent, Manager, Url, WebviewUrl, WebviewWindowBuilder};

const WINDOW: &str = "canvas";
const SESSION_COOKIE: &str = "canvas_session";

/// Structural facts about the current page; no course text leaves the page.
const PAGE_PROBE: &str = r##"(() => {
  try {
    const text = (document.body && document.body.innerText) || "";
    return {
      host: location.host,
      path: location.pathname,
      titleLength: document.title.length,
      assignmentShow: !!document.querySelector("#assignment_show"),
      userContent: document.querySelectorAll(".user_content").length,
      textLength: text.length,
      documentCookieNames: document.cookie.split(";").map(c => c.split("=")[0].trim()).filter(Boolean)
    };
  } catch (e) { return { error: String(e) }; }
})()"##;

/// Same-origin API call with the window's own session (what L2 relies on).
const API_PROBE: &str = r##"(() => {
  try {
    const x = new XMLHttpRequest();
    x.open("GET", "/api/v1/courses?per_page=1", false);
    x.setRequestHeader("Accept", "application/json");
    x.send();
    const body = x.responseText || "";
    return { status: x.status, contentType: x.getResponseHeader("content-type"),
             while1Prefix: body.startsWith("while(1);"), bodyLength: body.length };
  } catch (e) { return { error: String(e) }; }
})()"##;

pub fn run() {
    tauri::Builder::default()
        .setup(|app| {
            let raw = std::env::var("LINJA_CANVAS_URL")
                .map_err(|_| "set LINJA_CANVAS_URL, e.g. https://school.instructure.com")?;
            let canvas: Url = raw.parse()?;
            println!("[spike] opening Canvas window for host {}", canvas.host_str().unwrap_or("?"));

            WebviewWindowBuilder::new(app, WINDOW, WebviewUrl::External(canvas.clone()))
                .title("LINJA - Canvas (M0 window spike)")
                .inner_size(1100.0, 800.0)
                .on_page_load(|window, payload| {
                    if payload.event() == PageLoadEvent::Finished {
                        let url = payload.url();
                        println!("[spike] page loaded: {}{}", url.host_str().unwrap_or("?"), url.path());
                        let _ = window.eval_with_callback(PAGE_PROBE, |json| println!("[spike] page probe: {json}"));
                    }
                })
                .build()?;

            let handle = app.handle().clone();
            thread::spawn(move || watch_cookies(handle, canvas));
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running the LINJA window spike");
}

fn watch_cookies(handle: tauri::AppHandle, canvas: Url) {
    let mut last: BTreeSet<String> = BTreeSet::new();
    let api_ok = Arc::new(AtomicBool::new(false));
    let mut api_attempts = 0;
    for _ in 0..240 {
        thread::sleep(Duration::from_secs(5));
        let Some(window) = handle.get_webview_window(WINDOW) else { return };
        let cookies = match window.cookies_for_url(canvas.clone()) {
            Ok(c) => c,
            Err(err) => {
                println!("[spike] cookies_for_url failed: {err}");
                continue;
            }
        };
        let summary: BTreeSet<String> = cookies
            .iter()
            .map(|c| format!("{} httponly={:?} len={}", c.name(), c.http_only(), c.value().len()))
            .collect();
        if summary != last {
            println!("[spike] cookies for {}: {} found", canvas.host_str().unwrap_or("?"), summary.len());
            for line in &summary {
                println!("[spike]   {line}");
            }
            last = summary;
        }
        // Canvas issues an anonymous canvas_session before login (seen in the first run),
        // so the cookie alone does not mean "logged in". Probe from a non-login Canvas page
        // and retry until the API answers with JSON.
        let has_session = cookies.iter().any(|c| c.name() == SESSION_COOKIE);
        let on_canvas_page = window
            .url()
            .map(|u| u.host() == canvas.host() && !u.path().starts_with("/login"))
            .unwrap_or(false);
        if has_session && on_canvas_page && !api_ok.load(Ordering::SeqCst) && api_attempts < 20 {
            api_attempts += 1;
            let flag = Arc::clone(&api_ok);
            let _ = window.eval_with_callback(API_PROBE, move |json| {
                println!("[spike] api probe: {json}");
                if json.contains("\"status\":200") && json.contains("json") {
                    flag.store(true, Ordering::SeqCst);
                    println!("[spike] API reachable with the window's own session");
                }
            });
        }
    }
    println!("[spike] stopped watching after 20 minutes");
}

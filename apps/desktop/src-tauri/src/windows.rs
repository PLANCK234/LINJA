//! The windows (ARCHITECTURE §14): Dashboard, desktop pet, Canvas login, and one window
//! per course (REQUIREMENTS §4.10.0). Windows hold no business logic (rule 7): they load the
//! Dashboard web app from the local backend, and the pet only renders what /api/pet decides.
//!
//! Tauri notes (docs.rs, tauri 2.12.6): creating windows from synchronous event
//! handlers deadlocks on Windows, so callers spawn a thread; `cookies_for_url` returns
//! HTTP-only cookies and is also called off the main thread.

use std::{
    path::PathBuf,
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
    },
    thread,
    time::{Duration, Instant},
};

use tauri::{
    AppHandle, Manager, PhysicalPosition, Runtime, Url, WebviewUrl, WebviewWindow,
    WebviewWindowBuilder,
    webview::{NewWindowFeatures, NewWindowResponse},
    window::{Effect, EffectsBuilder},
};

use crate::{
    Shell,
    local_http::{self, Endpoint},
    notify, pet,
    support::{data_dir, t, t_with},
};

pub const DASHBOARD: &str = "dashboard";
pub const PET: &str = "pet";
pub const PET_QUIZ: &str = "pet-quiz";
pub const CANVAS: &str = "canvas";
const CANVAS_RENEW: &str = "canvas-renew";

fn page_url(ep: &Endpoint, route: &str, extra: &str) -> Result<Url, String> {
    // The token travels in the fragment, which is never sent to the server.
    format!(
        "{}/#{}?token={}&shell=1{}",
        ep.base_url(),
        route,
        ep.token,
        extra
    )
    .parse()
    .map_err(|e| format!("bad url: {e}"))
}

/// A web page outside LINJA: Canvas, a key page, a source. LINJA's own pages are on this computer.
fn outside_page(url: &Url) -> bool {
    matches!(url.scheme(), "http" | "https")
        && !matches!(url.host_str(), Some("127.0.0.1" | "localhost" | "[::1]"))
}

/// The system's default browser opens it (owner, 2026-11-28: "在 Canvas 中打开" did nothing in the
/// desktop app). Only http(s) URLs come here, as one argument; no shell reads them.
fn open_in_browser(url: &Url) {
    #[cfg(target_os = "windows")]
    let launched = std::process::Command::new("rundll32")
        .args(["url.dll,FileProtocolHandler", url.as_str()])
        .spawn();
    #[cfg(target_os = "macos")]
    let launched = std::process::Command::new("open").arg(url.as_str()).spawn();
    #[cfg(all(unix, not(target_os = "macos")))]
    let launched = std::process::Command::new("xdg-open")
        .arg(url.as_str())
        .spawn();
    if let Err(err) = launched {
        eprintln!("[linja] could not open {url} in the browser: {err}");
    }
}

/// A link that asks for a new window (target="_blank", window.open): an outside page goes to the
/// browser; anything else is left to the webview as before.
fn new_window<R: Runtime>(url: Url, _features: NewWindowFeatures) -> NewWindowResponse<R> {
    if outside_page(&url) {
        open_in_browser(&url);
        return NewWindowResponse::Deny;
    }
    NewWindowResponse::Allow
}

/// Links in the pet window use linja://open/<route>; the shell opens the Dashboard
/// there instead of navigating the pet window (no IPC needed for the remote page).
fn intercept_open(app: AppHandle) -> impl Fn(&Url) -> bool + Send + 'static {
    move |url: &Url| {
        // linja://drag: the pet page saw the mouse held down and moving. Dragging is
        // started from Rust while the button is still down, so the remote page needs
        // no window permission (DESIGN §6: the pet's position is the user's choice).
        if url.scheme() == "linja" && url.host_str() == Some("drag") {
            if let Some(window) = app.get_webview_window(PET) {
                app.state::<pet::PetLink>().end_walk();
                let _ = window.start_dragging();
            }
            return false;
        }
        // linja://pet/hit and linja://pet/walk (DESIGN §6, 2026-11-24).
        if url.scheme() == "linja" && url.host_str() == Some("pet") {
            if let Some(request) = pet::parse(url) {
                pet::handle(&app, request);
            }
            return false;
        }
        // linja://canvas-login: the Dashboard's "log in in a browser window" button
        // (REQUIREMENTS §5): the same login window as the tray item, no cookie pasting.
        if url.scheme() == "linja" && url.host_str() == Some("canvas-login") {
            let app = app.clone();
            thread::spawn(move || connect_canvas(&app));
            return false;
        }
        // linja://update/check and linja://update/install (ARCHITECTURE §14.1).
        if url.scheme() == "linja" && url.host_str() == Some("update") {
            let app = app.clone();
            let install = url.path() == "/install";
            thread::spawn(move || {
                if install {
                    crate::update::install(app);
                } else {
                    crate::update::check(app, true);
                }
            });
            return false;
        }
        // linja://window/courses/<id>: the course workspace, the one window of a course
        // (REQUIREMENTS §4.10.0, 2026-11-23).
        // linja://window/pet-quiz/<question id>: the pet's question, full size (2026-11-23).
        if url.scheme() == "linja" && url.host_str() == Some("window") {
            if let Some(id) = course_window_id(url) {
                let app = app.clone();
                thread::spawn(move || show_course(&app, id));
            } else if let Some(id) = pet_quiz_id(url) {
                let app = app.clone();
                thread::spawn(move || show_pet_quiz(&app, id));
            }
            return false;
        }
        // An outside page never replaces a LINJA window: the browser shows it.
        if outside_page(url) {
            open_in_browser(url);
            return false;
        }
        if url.scheme() == "linja" {
            let route = url.path().to_string();
            let app = app.clone();
            thread::spawn(move || show_dashboard(&app, &route));
            return false;
        }
        true
    }
}

pub fn show_dashboard(app: &AppHandle, route: &str) {
    // Checked again: the page may be here because its token died (ARCHITECTURE §14).
    let Some(ep) = app.state::<Shell>().supervisor.fresh_endpoint(&data_dir()) else {
        return;
    };
    let route = if route.is_empty() { "/" } else { route };
    // No material to show through on Linux: the page then paints its own background.
    let see_through = !cfg!(target_os = "linux");
    let extra = if see_through { "" } else { "&material=0" };
    if let Some(window) = app.get_webview_window(DASHBOARD) {
        if let Ok(url) = page_url(&ep, route, extra) {
            let _ = window.navigate(url);
        }
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
        return;
    }
    let Ok(url) = page_url(&ep, route, extra) else {
        return;
    };
    let built = WebviewWindowBuilder::new(app, DASHBOARD, WebviewUrl::External(url))
        // Browser data lives with LINJA's data (LINJA_HOME), not in the system profile.
        .data_directory(webview_data_dir())
        .title(t("window.dashboard"))
        .inner_size(1180.0, 780.0)
        .min_inner_size(360.0, 480.0)
        // DESIGN §4.1: system material behind the sidebar; the page paints the content area.
        .transparent(see_through)
        .effects(
            EffectsBuilder::new()
                // Each system takes the first one it knows: Windows 11, Windows 10, macOS.
                .effects([Effect::Mica, Effect::Acrylic, Effect::Sidebar])
                .build(),
        )
        .on_navigation(intercept_open(app.clone()))
        .on_new_window(new_window)
        .build();
    match built {
        Ok(window) => blend_new_window(&window),
        Err(err) => notify::send(app, &format!("{err}")),
    }
}

/// DESIGN §4.1 (owner, 2026-11-21): the system title bar keeps its controls, but takes the
/// page's colours, so a white bar no longer sits on the off-white page. Windows 11 DWM
/// attributes; older Windows ignores them. Values checked in the windows 0.62 bindings
/// (Graphics::Dwm): DWMWA_BORDER_COLOR 34, DWMWA_CAPTION_COLOR 35, DWMWA_TEXT_COLOR 36.
pub fn blend_title_bar(window: &tauri::Window) {
    #[cfg(windows)]
    if let Ok(hwnd) = window.hwnd() {
        set_title_bar_colours(hwnd.0, matches!(window.theme(), Ok(tauri::Theme::Dark)));
    }
    #[cfg(not(windows))]
    let _ = window;
}

fn blend_new_window(window: &WebviewWindow) {
    #[cfg(windows)]
    if let Ok(hwnd) = window.hwnd() {
        set_title_bar_colours(hwnd.0, matches!(window.theme(), Ok(tauri::Theme::Dark)));
    }
    #[cfg(not(windows))]
    let _ = window;
}

#[cfg(windows)]
fn set_title_bar_colours(hwnd: *mut core::ffi::c_void, dark: bool) {
    #[link(name = "dwmapi")]
    unsafe extern "system" {
        fn DwmSetWindowAttribute(
            hwnd: *mut core::ffi::c_void,
            attribute: u32,
            value: *const core::ffi::c_void,
            size: u32,
        ) -> i32;
    }
    // COLORREF is 0x00BBGGRR. DESIGN §2: page background, text, divider.
    let colours: [(u32, u32); 3] = if dark {
        [(35, 0x000A_0A0A), (36, 0x00FA_FAFA), (34, 0x0026_2626)]
    } else {
        [(35, 0x00F4_F5F5), (36, 0x000A_0A0A), (34, 0x00E5_E5E5)]
    };
    for (attribute, colour) in colours {
        // SAFETY: a live window handle and a 4-byte COLORREF that outlives the call; a
        // failure (older Windows) only leaves the system colours in place.
        unsafe {
            DwmSetWindowAttribute(hwnd, attribute, (&colour as *const u32).cast(), 4);
        }
    }
}

// ---------------------------------------------------------------- course

/// The course id in linja://window/courses/<id>.
fn course_window_id(url: &Url) -> Option<u64> {
    url.path()
        .strip_prefix("/courses/")?
        .trim_end_matches('/')
        .parse()
        .ok()
}

/// The question id in linja://window/pet-quiz/<id>.
fn pet_quiz_id(url: &Url) -> Option<u64> {
    url.path()
        .strip_prefix("/pet-quiz/")?
        .trim_end_matches('/')
        .parse()
        .ok()
}

/// The pet's quiz question in a window of a readable size (DESIGN §6, owner 2026-11-23: the
/// bubble, even opened up, is too small). One quiz window at a time: a new question replaces it.
pub fn show_pet_quiz(app: &AppHandle, question_id: u64) {
    if let Some(old) = app.get_webview_window(PET_QUIZ) {
        let _ = old.destroy();
    }
    open_page_window(
        app,
        PET_QUIZ.to_string(),
        format!("/pet-quiz/{question_id}"),
        "window.petQuiz",
        (720.0, 600.0),
    );
}

/// One window per course, its workspace: units, material, the Coach and practice (DESIGN
/// 课程工作台). Opening it again brings the existing window forward; it has no back link, so
/// it always shows this course.
pub fn show_course(app: &AppHandle, course_id: u64) {
    open_page_window(
        app,
        format!("course-{course_id}"),
        format!("/study/{course_id}"),
        "window.course",
        (1320.0, 860.0),
    );
}

fn open_page_window(app: &AppHandle, label: String, route: String, title: &str, size: (f64, f64)) {
    // Checked again: a backend restarted since the last window has a new token.
    let Some(ep) = app.state::<Shell>().supervisor.fresh_endpoint(&data_dir()) else {
        return;
    };
    if let Some(window) = app.get_webview_window(&label) {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
        return;
    }
    let Ok(url) = page_url(&ep, &route, "") else {
        return;
    };
    let built = WebviewWindowBuilder::new(app, &label, WebviewUrl::External(url))
        .data_directory(webview_data_dir())
        .title(t(title))
        .inner_size(size.0, size.1)
        .min_inner_size(420.0, 420.0)
        .on_navigation(intercept_open(app.clone()))
        .on_new_window(new_window)
        .build();
    match built {
        Ok(window) => blend_new_window(&window),
        Err(err) => notify::send(app, &format!("{err}")),
    }
}

// ------------------------------------------------------------------- pet

#[derive(serde::Serialize, serde::Deserialize)]
struct PetPlace {
    x: i32,
    y: i32,
}

fn pet_place_file() -> PathBuf {
    data_dir().join("desktop-pet.json")
}

/// One WebView2 profile for all three windows, inside LINJA's data directory: by
/// default it would grow in the system drive's user profile (REQUIREMENTS §4.7).
fn webview_data_dir() -> PathBuf {
    data_dir().join("webview")
}

pub fn save_pet_position(pos: PhysicalPosition<i32>) {
    let _ = std::fs::write(
        pet_place_file(),
        serde_json::json!({"x": pos.x, "y": pos.y}).to_string(),
    );
}

pub fn pet_route(focus: bool) -> &'static str {
    if focus { "/pet?focus=1" } else { "/pet" }
}

pub fn show_pet(app: &AppHandle) {
    let shell = app.state::<Shell>();
    let Some(ep) = shell.supervisor.endpoint() else {
        return;
    };
    if let Some(window) = app.get_webview_window(PET) {
        let _ = window.show();
        return;
    }
    let focus = shell.focus.load(Ordering::SeqCst);
    let (route, extra) = match pet_route(focus).split_once('?') {
        Some((r, q)) => (r.to_string(), format!("&{q}")),
        None => (pet_route(focus).to_string(), String::new()),
    };
    let Ok(url) = page_url(&ep, &route, &extra) else {
        return;
    };
    app.state::<pet::PetLink>().new_page();
    let built = WebviewWindowBuilder::new(app, PET, WebviewUrl::External(url))
        // Browser data lives with LINJA's data (LINJA_HOME), not in the system profile.
        .data_directory(webview_data_dir())
        .title("LINJA")
        .inner_size(360.0, 460.0) // the 1.2x pet plus room for a bubble above it (DESIGN §6)
        .transparent(true)
        .decorations(false)
        .shadow(false)
        .resizable(false)
        .always_on_top(true)
        .skip_taskbar(true)
        .focused(false) // DESIGN §6: never takes keyboard focus
        .accept_first_mouse(true) // macOS: the click that wakes her counts (other systems: always)
        .on_navigation(intercept_open(app.clone()))
        .on_new_window(new_window)
        .build();
    match built {
        Ok(window) => place_pet(&window),
        Err(err) => notify::send(app, &format!("{err}")),
    }
}

/// Whether enough of the window is on some monitor to take hold of it: the screen it was left
/// on may be gone (a laptop away from its desk).
fn within_reach(at: (i32, i32), size: (i32, i32), screens: &[(i32, i32, i32, i32)]) -> bool {
    let (cx, cy) = (at.0 + size.0 / 2, at.1 + size.1 * 3 / 4); // she stands in the lower half
    screens
        .iter()
        .any(|&(x, y, w, h)| cx >= x && cx < x + w && cy >= y && cy < y + h)
}

/// Last position the user dragged it to, else the bottom-right corner of the screen.
fn place_pet(window: &WebviewWindow) {
    let saved = std::fs::read_to_string(pet_place_file())
        .ok()
        .and_then(|raw| serde_json::from_str::<PetPlace>(&raw).ok());
    let size = window.outer_size().unwrap_or_default();
    let size = (size.width as i32, size.height as i32);
    let screens: Vec<_> = window
        .available_monitors()
        .unwrap_or_default()
        .iter()
        .map(|m| {
            let (p, s) = (m.position(), m.size());
            (p.x, p.y, s.width as i32, s.height as i32)
        })
        .collect();
    if let Some(p) = saved
        && (screens.is_empty() || within_reach((p.x, p.y), size, &screens))
    {
        let _ = window.set_position(PhysicalPosition::new(p.x, p.y));
        return;
    }
    if let Ok(Some(monitor)) = window.primary_monitor() {
        // The work area leaves out the taskbar, the Dock and the menu bar.
        let area = monitor.work_area();
        let margin = (24.0 * monitor.scale_factor()) as i32;
        let x = area.position.x + area.size.width as i32 - size.0 - margin;
        let y = area.position.y + area.size.height as i32 - size.1 - margin;
        let _ = window.set_position(PhysicalPosition::new(x, y));
    }
}

pub fn reload_pet(app: &AppHandle) {
    if let Some(window) = app.get_webview_window(PET) {
        let _ = window.destroy();
    }
    show_pet(app);
}

// ---------------------------------------------------------------- canvas

/// "Logged in" is judged by the API answering JSON, not by the cookie existing:
/// Canvas issues an anonymous session before login (docs/spikes/m0-window.local.md).
const LOGIN_PROBE: &str = r##"(() => {
  try {
    const x = new XMLHttpRequest();
    x.open("GET", "/api/v1/courses?per_page=1", false);
    x.setRequestHeader("Accept", "application/json");
    x.send();
    return { status: x.status, json: (x.getResponseHeader("content-type") || "").includes("json") };
  } catch (e) { return { status: 0, json: false }; }
})()"##;

/// The school's Canvas, from the settings.
fn canvas_base(ep: &Endpoint) -> Option<Url> {
    let settings: serde_json::Value = match local_http::get(ep, "/api/settings") {
        Ok((200, body)) => serde_json::from_str(&body).unwrap_or_default(),
        _ => serde_json::Value::Null,
    };
    settings["canvas"]["base_url"]
        .as_str()
        .filter(|s| !s.is_empty())
        .and_then(|s| s.parse::<Url>().ok())
}

fn canvas_window(app: &AppHandle, label: &str, base: &Url) -> Option<WebviewWindow> {
    WebviewWindowBuilder::new(app, label, WebviewUrl::External(base.clone()))
        // Browser data lives with LINJA's data (LINJA_HOME), not in the system profile. Both
        // windows share it: what the school's login page remembers is there for the next time.
        .data_directory(webview_data_dir())
        .title(t("window.canvas"))
        .inner_size(1000.0, 760.0)
        .visible(label == CANVAS)
        .focused(label == CANVAS)
        .skip_taskbar(label != CANVAS)
        .build()
        .ok()
}

pub fn connect_canvas(app: &AppHandle) {
    let Some(ep) = app.state::<Shell>().supervisor.endpoint() else {
        return;
    };
    let Some(base) = canvas_base(&ep) else {
        notify::send(app, &t("notify.canvas_needs_url"));
        show_dashboard(app, "/settings");
        return;
    };
    if let Some(window) = app.get_webview_window(CANVAS) {
        let _ = window.set_focus();
        return;
    }
    let Some(window) = canvas_window(app, CANVAS, &base) else {
        return;
    };
    let app = app.clone();
    thread::spawn(move || {
        let limit = Duration::from_secs(15 * 60);
        let Some(session) = wait_for_login(&app, &window, CANVAS, &base, limit) else {
            return; // closed, or left alone
        };
        match session.and_then(|header| hand_over(&ep, &header)) {
            Ok(n) => {
                notify::send(
                    &app,
                    &t_with("notify.canvas_connected", &[("n", &n.to_string())]),
                );
                let _ = window.destroy();
            }
            Err(detail) => notify::send(
                &app,
                &t_with("notify.canvas_failed", &[("detail", &detail)]),
            ),
        }
    });
}

/// The session has ended (ARCHITECTURE §6 会话续期): get back in with what the school's login
/// page remembers, without showing anything. Nothing is said either way: the backend knows
/// when it has worked, and tells the student when it has not. Blocks for up to a minute.
pub fn renew_canvas(app: &AppHandle) {
    let Some(ep) = app.state::<Shell>().supervisor.endpoint() else {
        return;
    };
    if app.get_webview_window(CANVAS).is_some() || app.get_webview_window(CANVAS_RENEW).is_some() {
        return; // someone is at it
    }
    let Some(window) = canvas_base(&ep).and_then(|base| {
        let w = canvas_window(app, CANVAS_RENEW, &base)?;
        let limit = Duration::from_secs(60);
        if let Some(Ok(header)) = wait_for_login(app, &w, CANVAS_RENEW, &base, limit) {
            let _ = hand_over(&ep, &header);
        }
        Some(w)
    }) else {
        return;
    };
    let _ = window.destroy();
}

/// Whether the backend says the session is lost.
pub fn canvas_lost(app: &AppHandle) -> bool {
    let Some(ep) = app.state::<Shell>().supervisor.endpoint() else {
        return false;
    };
    match local_http::get(&ep, "/api/sync/status") {
        Ok((200, body)) => serde_json::from_str::<serde_json::Value>(&body)
            .is_ok_and(|v| v["lost"].as_bool().unwrap_or(false)),
        _ => false,
    }
}

/// The session's cookies once Canvas answers as a logged-in user; None when the window was
/// closed or the time is up.
fn wait_for_login(
    app: &AppHandle,
    window: &WebviewWindow,
    label: &str,
    base: &Url,
    limit: Duration,
) -> Option<Result<String, String>> {
    let logged_in = Arc::new(AtomicBool::new(false));
    let started = Instant::now();
    while started.elapsed() < limit {
        thread::sleep(Duration::from_secs(3));
        app.get_webview_window(label)?; // the user closed the window
        let on_canvas = window
            .url()
            .map(|u| u.host() == base.host() && !u.path().starts_with("/login"))
            .unwrap_or(false);
        if !on_canvas {
            continue;
        }
        let flag = Arc::clone(&logged_in);
        let _ = window.eval_with_callback(LOGIN_PROBE, move |json| {
            if json.contains("\"status\":200") && json.contains("\"json\":true") {
                flag.store(true, Ordering::SeqCst);
            }
        });
        thread::sleep(Duration::from_millis(800));
        if !logged_in.load(Ordering::SeqCst) {
            continue;
        }
        return Some(
            window
                .cookies_for_url(base.clone())
                .map(|cookies| {
                    cookies
                        .iter()
                        .map(|c| format!("{}={}", c.name(), c.value()))
                        .collect::<Vec<_>>()
                        .join("; ")
                })
                .map_err(|err| err.to_string()),
        );
    }
    None
}

/// Hand the session straight to the backend, which keeps it in the OS keychain only (rule 9).
/// It is never written to disk or logged by the shell. Returns the number of courses.
fn hand_over(ep: &Endpoint, header: &str) -> Result<u64, String> {
    let body = serde_json::json!({ "secret": header }).to_string();
    match local_http::post(
        ep,
        "/api/sources/canvas/login",
        &body,
        Duration::from_secs(60),
    ) {
        Ok((200, resp)) => Ok(serde_json::from_str::<serde_json::Value>(&resp)
            .ok()
            .and_then(|v| v["courses"].as_u64())
            .unwrap_or(0)),
        Ok((_, resp)) => Err(resp.chars().take(120).collect()),
        Err(err) => Err(err),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_place_on_a_screen_that_is_gone_is_not_used() {
        let one = [(0, 0, 1920, 1080)];
        assert!(within_reach((1500, 600), (360, 460), &one));
        assert!(!within_reach((2500, 600), (360, 460), &one));
        assert!(within_reach(
            (2500, 600),
            (360, 460),
            &[(0, 0, 1920, 1080), (1920, 0, 1920, 1080)]
        ));
        assert!(!within_reach((100, 1000), (360, 460), &one));
    }

    #[test]
    fn only_pages_outside_linja_go_to_the_browser() {
        let out = |u: &str| outside_page(&u.parse::<Url>().unwrap());
        assert!(out(
            "https://school.instructure.com/courses/1/assignments/2"
        ));
        assert!(out("http://example.org/"));
        assert!(!out("http://127.0.0.1:8765/#/assignments/3"));
        assert!(!out("http://localhost:5173/"));
        assert!(!out("linja://window/courses/12"));
        assert!(!out("file:///C:/Windows/notepad.exe"));
    }

    #[test]
    fn course_window_links_name_a_course() {
        let id = |u: &str| course_window_id(&u.parse::<Url>().unwrap());
        assert_eq!(id("linja://window/courses/12"), Some(12));
        let quiz = |s: &str| pet_quiz_id(&s.parse::<Url>().unwrap());
        assert_eq!(quiz("linja://window/pet-quiz/31"), Some(31));
        assert_eq!(quiz("linja://window/pet-quiz/x"), None);
        assert_eq!(quiz("linja://window/courses/31"), None);
        assert_eq!(id("linja://window/courses/12/"), Some(12));
        assert_eq!(id("linja://window/courses/x"), None);
        assert_eq!(id("linja://window/settings"), None);
    }
}

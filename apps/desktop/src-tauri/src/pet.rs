//! What the pet window needs from the system and a web page cannot have (ARCHITECTURE §14,
//! DESIGN §6): where the mouse is outside the window, clicks going through the empty parts of
//! it, and going for a walk. Only positions are read and only LINJA's own window moves; no
//! mouse or keyboard event is ever made (AGENTS.md rule 11).
//!
//! Tauri notes (tauri 2.12.6, tao 0.37.2): `cursor_position` is in physical pixels from the
//! top left of the desktop; on macOS it is scaled by the primary monitor while window
//! positions are scaled by the window's own; on Wayland it is always (0, 0).

use std::{
    path::Path,
    sync::{
        Mutex,
        atomic::{AtomicU64, Ordering},
    },
    thread,
    time::{Duration, Instant},
};

use tauri::{AppHandle, Manager, PhysicalPosition, Url, WebviewWindow};

use crate::windows::PET;

const LOOK_EVERY: Duration = Duration::from_millis(50);
const MOST_RECTS: usize = 16;
const WALK_STEP: Duration = Duration::from_millis(16);
const LONGEST_WALK_MS: u64 = 10_000;

/// A part of the page that takes clicks, in CSS pixels.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Rect {
    x: f64,
    y: f64,
    w: f64,
    h: f64,
}

#[derive(Debug, PartialEq)]
pub enum Request {
    Hit(Vec<Rect>),
    Walk { dx: f64, ms: u64 },
}

#[derive(Default)]
pub struct PetLink {
    hits: Mutex<Vec<Rect>>,
    /// Where she stood before the walk: her place is the user's choice and is not changed by it.
    home: Mutex<Option<PhysicalPosition<i32>>>,
    /// Counts walks, so that a newer walk or a drag ends the one before.
    walks: AtomicU64,
    /// Counts pet windows: a new one starts out taking every click.
    pages: AtomicU64,
}

impl PetLink {
    pub fn is_walking(&self) -> bool {
        self.home.lock().expect("pet home").is_some()
    }

    /// The user took hold of her, or the window is new.
    pub fn end_walk(&self) {
        self.walks.fetch_add(1, Ordering::SeqCst);
        *self.home.lock().expect("pet home") = None;
    }

    pub fn new_page(&self) {
        self.end_walk();
        self.hits.lock().expect("pet hits").clear();
        self.pages.fetch_add(1, Ordering::SeqCst);
    }
}

/// linja://pet/hit?r=x,y,w,h;... and linja://pet/walk?dx=300&ms=3000. Anything else is ignored.
pub fn parse(url: &Url) -> Option<Request> {
    let value = |name: &str| {
        url.query_pairs()
            .find(|(k, _)| k == name)
            .map(|(_, v)| v.into_owned())
    };
    match url.path() {
        "/hit" => {
            let mut rects = Vec::new();
            for part in value("r")?.split(';').filter(|p| !p.is_empty()) {
                let n: Vec<f64> = part
                    .split(',')
                    .map(|v| v.parse::<f64>().ok().filter(|v| v.is_finite()))
                    .collect::<Option<_>>()?;
                let [x, y, w, h] = n[..] else { return None };
                rects.push(Rect { x, y, w, h });
            }
            rects.truncate(MOST_RECTS);
            Some(Request::Hit(rects))
        }
        "/walk" => {
            let dx = value("dx")?.parse::<f64>().ok().filter(|v| v.is_finite())?;
            let ms = value("ms")?.parse::<u64>().ok()?.min(LONGEST_WALK_MS);
            Some(Request::Walk { dx, ms })
        }
        _ => None,
    }
}

pub fn handle(app: &AppHandle, request: Request) {
    match request {
        Request::Hit(rects) => *app.state::<PetLink>().hits.lock().expect("pet hits") = rects,
        Request::Walk { dx, ms } => {
            let app = app.clone();
            thread::spawn(move || walk(&app, dx, ms));
        }
    }
}

/// Clicks go through when the mouse is outside every part that takes them. Without any part
/// reported yet nothing goes through: better in the way than out of reach.
fn lets_through(rects: &[Rect], x: f64, y: f64) -> bool {
    !rects.is_empty()
        && !rects
            .iter()
            .any(|r| x >= r.x && x < r.x + r.w && y >= r.y && y < r.y + r.h)
}

/// The mouse in the page's CSS pixels.
fn in_page(
    cursor: (f64, f64),
    window: (f64, f64),
    window_scale: f64,
    cursor_scale: f64,
) -> (f64, f64) {
    (
        cursor.0 / cursor_scale - window.0 / window_scale,
        cursor.1 / cursor_scale - window.1 / window_scale,
    )
}

/// In a Wayland session the mouse cannot be followed: natively it reads (0, 0), and through
/// XWayland it stands still over every other program's window, so a pet that once let clicks
/// through would never notice the mouse coming back.
fn mouse_can_be_followed(os: &str, wayland: bool) -> bool {
    os != "linux" || !wayland
}

/// Whether a Wayland compositor is there. GTK also finds one through its default socket, without
/// WAYLAND_DISPLAY.
fn in_wayland_session() -> bool {
    let var = |name: &str| std::env::var(name).unwrap_or_default();
    !var("WAYLAND_DISPLAY").is_empty()
        || var("XDG_SESSION_TYPE") == "wayland"
        || Path::new(&var("XDG_RUNTIME_DIR"))
            .join("wayland-0")
            .exists()
}

/// What the watcher remembers between two looks.
#[derive(Default)]
struct Seen {
    page: u64,
    through: bool,
    told: Option<(f64, f64)>,
    stood: Option<PhysicalPosition<i32>>,
}

/// Follow the mouse for as long as the shell runs.
pub fn watch(app: AppHandle) {
    let follow = mouse_can_be_followed(std::env::consts::OS, in_wayland_session());
    thread::spawn(move || {
        let mut seen = Seen::default();
        loop {
            thread::sleep(LOOK_EVERY);
            let page = app.state::<PetLink>().pages.load(Ordering::SeqCst);
            if page != seen.page {
                seen = Seen {
                    page,
                    ..Seen::default()
                };
            }
            match app.get_webview_window(PET) {
                Some(pet) if pet.is_visible().unwrap_or(false) => {
                    look(&app, &pet, follow, &mut seen);
                }
                _ => thread::sleep(LOOK_EVERY * 5),
            }
        }
    });
}

fn look(app: &AppHandle, pet: &WebviewWindow, follow: bool, seen: &mut Seen) {
    let (Ok(at), Ok(scale)) = (pet.inner_position(), pet.scale_factor()) else {
        return;
    };
    let link = app.state::<PetLink>();
    // How far she was carried, for her hair and arms to swing. Walking is not being carried.
    if let Some(before) = seen.stood.replace(at)
        && before != at
        && !link.is_walking()
    {
        let dx = f64::from(at.x - before.x) / scale;
        let dy = f64::from(at.y - before.y) / scale;
        tell(pet, &format!("{{moved:[{dx:.1},{dy:.1}]}}"));
    }
    if !follow {
        return;
    }
    let Ok(cursor) = pet.cursor_position() else {
        if seen.through {
            seen.through = pet.set_ignore_cursor_events(false).is_err();
        }
        return;
    };
    let cursor_scale = if cfg!(target_os = "macos") {
        match pet.primary_monitor() {
            Ok(Some(m)) => m.scale_factor(),
            _ => scale,
        }
    } else {
        scale
    };
    let (x, y) = in_page(
        (cursor.x, cursor.y),
        (f64::from(at.x), f64::from(at.y)),
        scale,
        cursor_scale,
    );
    let want = lets_through(&link.hits.lock().expect("pet hits"), x, y);
    if want != seen.through && pet.set_ignore_cursor_events(want).is_ok() {
        seen.through = want;
    }
    if seen
        .told
        .is_none_or(|(a, b)| (a - x).abs() >= 2.0 || (b - y).abs() >= 2.0)
    {
        seen.told = Some((x, y));
        tell(pet, &format!("{{cursor:[{x:.0},{y:.0}]}}"));
    }
}

fn tell(pet: &WebviewWindow, event: &str) {
    let _ = pet.eval(format!("window.linjaPet&&window.linjaPet({event})"));
}

/// Where a walk may end: inside the work area of the monitor she stands on.
fn walk_end(home: i32, dx: i32, width: i32, area: (i32, i32)) -> i32 {
    let (left, right) = (area.0, (area.0 + area.1 - width).max(area.0));
    // She may stand outside already (half behind the edge of the screen): then not further out.
    (home + dx).clamp(left.min(home), right.max(home))
}

/// Move the window; ``dx`` 0 walks back to where she came from.
fn walk(app: &AppHandle, dx: f64, ms: u64) {
    let Some(pet) = app.get_webview_window(PET) else {
        return;
    };
    let (Ok(from), Ok(size), Ok(scale), Ok(Some(monitor))) = (
        pet.outer_position(),
        pet.outer_size(),
        pet.scale_factor(),
        pet.current_monitor(),
    ) else {
        return;
    };
    let link = app.state::<PetLink>();
    let back = dx == 0.0;
    let (home, turn) = {
        let mut home = link.home.lock().expect("pet home");
        if back && home.is_none() {
            return; // she was dragged in the meantime and stays where she was put
        }
        let turn = link.walks.fetch_add(1, Ordering::SeqCst) + 1;
        (*home.get_or_insert(from), turn)
    };
    let to = if back {
        home
    } else {
        let area = monitor.work_area();
        let x = walk_end(
            home.x,
            (dx * scale) as i32,
            size.width as i32,
            (area.position.x, area.size.width as i32),
        );
        PhysicalPosition::new(x, from.y)
    };
    let started = Instant::now();
    loop {
        let p = (started.elapsed().as_millis() as f64 / ms.max(1) as f64).min(1.0);
        let k = p * p * (3.0 - 2.0 * p);
        let step = |a: i32, b: i32| a + (f64::from(b - a) * k).round() as i32;
        if link.walks.load(Ordering::SeqCst) != turn {
            return; // dragged, or a newer walk
        }
        let _ = pet.set_position(PhysicalPosition::new(
            step(from.x, to.x),
            step(from.y, to.y),
        ));
        if p >= 1.0 {
            break;
        }
        thread::sleep(WALK_STEP);
    }
    if back {
        // The last move event may still be on its way; it must not be taken for a drag.
        thread::sleep(Duration::from_millis(200));
        if link.walks.load(Ordering::SeqCst) == turn {
            link.end_walk();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn request(s: &str) -> Option<Request> {
        parse(&s.parse::<Url>().unwrap())
    }

    #[test]
    fn the_page_reports_what_takes_clicks() {
        let r = |x, y, w, h| Rect { x, y, w, h };
        assert_eq!(
            request("linja://pet/hit?r=140,226,212,233;8,10,300,90"),
            Some(Request::Hit(vec![
                r(140.0, 226.0, 212.0, 233.0),
                r(8.0, 10.0, 300.0, 90.0)
            ]))
        );
        assert_eq!(request("linja://pet/hit?r="), Some(Request::Hit(vec![])));
        assert_eq!(request("linja://pet/hit"), None);
        assert_eq!(request("linja://pet/hit?r=1,2,3"), None);
        assert_eq!(request("linja://pet/hit?r=1,2,NaN,4"), None);
        assert_eq!(request("linja://pet/other?r=1,2,3,4"), None);
        let many = "1,1,1,1;".repeat(40);
        let Some(Request::Hit(rects)) = request(&format!("linja://pet/hit?r={many}")) else {
            panic!("not a hit report");
        };
        assert_eq!(rects.len(), MOST_RECTS);
    }

    #[test]
    fn clicks_go_through_only_outside_and_only_once_the_page_has_spoken() {
        let rects = [Rect {
            x: 10.0,
            y: 10.0,
            w: 20.0,
            h: 20.0,
        }];
        assert!(!lets_through(&[], 500.0, 500.0));
        assert!(!lets_through(&rects, 15.0, 15.0));
        assert!(lets_through(&rects, 31.0, 15.0));
        assert!(lets_through(&rects, -4.0, 15.0));
    }

    #[test]
    fn the_mouse_is_given_in_page_pixels_whatever_the_scaling() {
        assert_eq!(
            in_page((700.0, 400.0), (400.0, 100.0), 2.0, 2.0),
            (150.0, 150.0)
        );
        // macOS, two monitors of different density.
        assert_eq!(
            in_page((700.0, 400.0), (200.0, 100.0), 1.0, 2.0),
            (150.0, 100.0)
        );
    }

    #[test]
    fn a_wayland_session_never_lets_clicks_through() {
        assert!(!mouse_can_be_followed("linux", true));
        assert!(mouse_can_be_followed("linux", false));
        assert!(mouse_can_be_followed("windows", true));
        assert!(mouse_can_be_followed("macos", true));
    }

    #[test]
    fn a_walk_stays_on_the_screen() {
        assert_eq!(
            request("linja://pet/walk?dx=-300&ms=3000"),
            Some(Request::Walk {
                dx: -300.0,
                ms: 3000
            })
        );
        assert_eq!(
            request("linja://pet/walk?dx=1&ms=999999"),
            Some(Request::Walk {
                dx: 1.0,
                ms: LONGEST_WALK_MS
            })
        );
        assert_eq!(request("linja://pet/walk?dx=inf&ms=10"), None);
        assert_eq!(walk_end(1500, 300, 360, (0, 1920)), 1560);
        assert_eq!(walk_end(100, -300, 360, (0, 1920)), 0);
        assert_eq!(walk_end(1700, 300, 360, (0, 1920)), 1700);
        assert_eq!(walk_end(-50, -300, 360, (0, 1920)), -50);
        assert_eq!(walk_end(2000, -300, 360, (1920, 1920)), 1920);
    }

    #[test]
    fn a_drag_ends_the_walk_and_a_new_window_starts_over() {
        let link = PetLink::default();
        *link.home.lock().unwrap() = Some(PhysicalPosition::new(4, 5));
        assert!(link.is_walking());
        let before = link.walks.load(Ordering::SeqCst);
        link.end_walk();
        assert!(!link.is_walking());
        assert_ne!(link.walks.load(Ordering::SeqCst), before);
        handle_hits(&link);
        link.new_page();
        assert!(link.hits.lock().unwrap().is_empty());
        assert_eq!(link.pages.load(Ordering::SeqCst), 1);
    }

    fn handle_hits(link: &PetLink) {
        *link.hits.lock().unwrap() = vec![Rect {
            x: 0.0,
            y: 0.0,
            w: 1.0,
            h: 1.0,
        }];
    }
}

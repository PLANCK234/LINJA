//! LINJA desktop shell (ARCHITECTURE §14): keeps the backend running, tray menu, the
//! pet / Dashboard / Canvas windows, system notifications and wake-from-sleep.
//! No business logic lives here (AGENTS.md rule 7).

mod backend;
mod instance;
mod local_http;
mod notify;
mod pet;
mod support;
mod windows;

use std::{
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
    },
    thread,
    time::Duration,
};

use tauri::{
    AppHandle, Manager, RunEvent, WindowEvent,
    menu::{Menu, MenuItem, PredefinedMenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
};

use support::{backend_dir, data_dir, t, t_with};

pub struct Shell {
    pub supervisor: Arc<backend::Supervisor>,
    pub focus: AtomicBool,
    pub pet_visible: AtomicBool,
}

fn on_menu(app: &AppHandle, id: &str) {
    let app = app.clone();
    let id = id.to_string();
    // Menu handlers are event handlers: window work goes to a thread (Windows deadlock).
    thread::spawn(move || match id.as_str() {
        "open" => windows::show_dashboard(&app, "/"),
        "pet" => toggle_pet(&app),
        "focus" => toggle_focus(&app),
        "canvas" => windows::connect_canvas(&app),
        "sync" => sync_now(&app),
        "quit" => {
            app.state::<Shell>().supervisor.shutdown();
            app.exit(0);
        }
        _ => {}
    });
}

fn toggle_pet(app: &AppHandle) {
    let shell = app.state::<Shell>();
    let visible = !shell.pet_visible.load(Ordering::SeqCst);
    shell.pet_visible.store(visible, Ordering::SeqCst);
    if visible {
        windows::show_pet(app);
    } else if let Some(w) = app.get_webview_window(windows::PET) {
        let _ = w.hide();
    }
    refresh_menu(app);
}

fn toggle_focus(app: &AppHandle) {
    let shell = app.state::<Shell>();
    let focus = !shell.focus.load(Ordering::SeqCst);
    shell.focus.store(focus, Ordering::SeqCst);
    if shell.pet_visible.load(Ordering::SeqCst) {
        windows::reload_pet(app);
    }
    refresh_menu(app);
}

fn sync_now(app: &AppHandle) {
    let Some(ep) = app.state::<Shell>().supervisor.endpoint() else {
        return;
    };
    match local_http::post(
        &ep,
        "/api/sources/canvas/sync",
        "{}",
        Duration::from_secs(600),
    ) {
        Ok((200, body)) => {
            let v: serde_json::Value = serde_json::from_str(&body).unwrap_or_default();
            let (new, changed) = (
                v["new"].as_u64().unwrap_or(0),
                v["changed"].as_u64().unwrap_or(0),
            );
            notify::send(
                app,
                &t_with(
                    "notify.sync_done",
                    &[("new", &new.to_string()), ("changed", &changed.to_string())],
                ),
            );
        }
        Ok((_, body)) => {
            let detail: String = body.chars().take(120).collect();
            notify::send(app, &t_with("notify.sync_failed", &[("detail", &detail)]));
        }
        Err(err) => notify::send(app, &t_with("notify.sync_failed", &[("detail", &err)])),
    }
}

fn build_menu(app: &AppHandle) -> tauri::Result<Menu<tauri::Wry>> {
    let shell = app.state::<Shell>();
    let pet_label = if shell.pet_visible.load(Ordering::SeqCst) {
        t("tray.pet.hide")
    } else {
        t("tray.pet.show")
    };
    let focus_label = if shell.focus.load(Ordering::SeqCst) {
        t("tray.focus.on")
    } else {
        t("tray.focus.off")
    };
    Menu::with_items(
        app,
        &[
            &MenuItem::with_id(app, "open", t("tray.open"), true, None::<&str>)?,
            &PredefinedMenuItem::separator(app)?,
            &MenuItem::with_id(app, "pet", pet_label, true, None::<&str>)?,
            &MenuItem::with_id(app, "focus", focus_label, true, None::<&str>)?,
            &PredefinedMenuItem::separator(app)?,
            &MenuItem::with_id(app, "canvas", t("tray.canvas"), true, None::<&str>)?,
            &MenuItem::with_id(app, "sync", t("tray.sync"), true, None::<&str>)?,
            &PredefinedMenuItem::separator(app)?,
            &MenuItem::with_id(app, "quit", t("tray.quit"), true, None::<&str>)?,
        ],
    )
}

pub(crate) fn refresh_menu(app: &AppHandle) {
    if let (Some(tray), Ok(menu)) = (app.tray_by_id("main"), build_menu(app)) {
        let _ = tray.set_menu(Some(menu));
    }
}

/// A Wayland program may not place its own window, so the pet could not stand where it was left:
/// through XWayland it can (ARCHITECTURE §14). Wherever there is an X server it is asked first;
/// WAYLAND_DISPLAY cannot be relied on, because GTK also finds a compositor without it. What the
/// user chose is left alone.
fn prefers_x11(gdk_backend: Option<&str>, display: Option<&str>) -> bool {
    gdk_backend.is_none() && display.is_some_and(|d| !d.is_empty())
}

pub fn run() {
    if cfg!(target_os = "linux") {
        let var = |name: &str| std::env::var(name).ok();
        if prefers_x11(var("GDK_BACKEND").as_deref(), var("DISPLAY").as_deref()) {
            // SAFETY: the first thing the program does; no other thread exists yet.
            unsafe { std::env::set_var("GDK_BACKEND", "x11") };
        }
    }
    // Opening LINJA again shows the running one instead of starting a second (ARCHITECTURE §14).
    let _instance_lock = match instance::claim(&data_dir()) {
        instance::Start::Only(lock) => lock,
        instance::Start::AlreadyRunning => {
            instance::ask_running_shell_to_show(&data_dir());
            return;
        }
    };
    support::load_language();
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_notification::init())
        .manage(pet::PetLink::default())
        .manage(Shell {
            supervisor: Arc::new(backend::Supervisor::default()),
            focus: AtomicBool::new(false),
            pet_visible: AtomicBool::new(true),
        })
        .setup(|app| {
            let handle = app.handle().clone();
            TrayIconBuilder::with_id("main")
                .icon(app.default_window_icon().cloned().expect("bundle icon"))
                .tooltip(t("tray.tooltip"))
                .menu(&build_menu(&handle)?)
                .show_menu_on_left_click(false)
                .on_menu_event(|app, event| on_menu(app, event.id().as_ref()))
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        ..
                    } = event
                    {
                        let app = tray.app_handle().clone();
                        thread::spawn(move || windows::show_dashboard(&app, "/"));
                    }
                })
                .build(app)?;

            let shown = handle.clone();
            instance::watch_show_requests(data_dir(), move || {
                let app = shown.clone();
                thread::spawn(move || windows::show_dashboard(&app, "/"));
            });

            // Start (or attach to) the backend, then open the windows.
            thread::spawn(move || {
                let shell = handle.state::<Shell>();
                let supervisor = Arc::clone(&shell.supervisor);
                match supervisor.ensure(&data_dir(), &backend_dir()) {
                    Ok(_) => {
                        windows::show_pet(&handle);
                        pet::watch(handle.clone());
                        windows::show_dashboard(&handle, "/");
                        notify::watch_events(handle.clone());
                        notify::watch_wake(handle.clone());
                        let app = handle.clone();
                        supervisor.guard(data_dir(), backend_dir(), move |restarted| {
                            if restarted {
                                // A new backend has a new token: reload the windows with it.
                                notify::send(&app, &t("notify.backend_restarted"));
                                windows::reload_pet(&app);
                                if app.get_webview_window(windows::DASHBOARD).is_some() {
                                    windows::show_dashboard(&app, "/");
                                }
                            } else {
                                notify::send(&app, &t("notify.backend_gave_up"));
                            }
                        });
                    }
                    Err(err) => {
                        notify::send(&handle, &t("notify.backend_failed"));
                        eprintln!("[linja] backend: {err}");
                    }
                }
            });
            Ok(())
        })
        .on_window_event(|window, event| match event {
            // Closing the Dashboard or the pet only hides it; LINJA keeps running in the tray.
            WindowEvent::CloseRequested { api, .. } if window.label() != windows::CANVAS => {
                api.prevent_close();
                let _ = window.hide();
                if window.label() == windows::PET {
                    window
                        .app_handle()
                        .state::<Shell>()
                        .pet_visible
                        .store(false, Ordering::SeqCst);
                    refresh_menu(window.app_handle());
                }
            }
            // The title bar follows the system's light or dark mode (DESIGN §4.1).
            WindowEvent::ThemeChanged(_) if window.label() != windows::PET => {
                windows::blend_title_bar(window)
            }
            WindowEvent::Moved(pos) if window.label() == windows::PET => {
                // A walk is not the user's choice of a place.
                if !window.state::<pet::PetLink>().is_walking() {
                    windows::save_pet_position(*pos)
                }
            }
            _ => {}
        })
        .build(tauri::generate_context!())
        .expect("error while building the LINJA shell");

    app.run(|app, event| match event {
        // Keep running in the tray when the last window closes; "退出" exits explicitly.
        RunEvent::ExitRequested {
            code: None, api, ..
        } => api.prevent_exit(),
        RunEvent::Exit => app.state::<Shell>().supervisor.shutdown(),
        _ => {}
    });
}

#[cfg(test)]
mod tests {
    use super::prefers_x11;

    #[test]
    fn xwayland_is_chosen_only_where_it_exists_and_nothing_was_set() {
        assert!(prefers_x11(None, Some(":0")));
        assert!(!prefers_x11(Some("wayland"), Some(":0")));
        assert!(!prefers_x11(None, Some("")));
        assert!(!prefers_x11(None, None));
    }
}

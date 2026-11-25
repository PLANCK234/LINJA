//! Starts and guards the backend (ARCHITECTURE §14). The backend stays independent
//! (rule 8): the shell attaches to one that is already running, and otherwise starts
//! its own (runtime.rs) and restarts it if it dies.

use std::{
    fs::OpenOptions,
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    sync::{
        Arc, Mutex, RwLock,
        atomic::{AtomicBool, Ordering},
    },
    thread,
    time::{Duration, Instant},
};

use crate::{
    local_http::{self, Endpoint},
    runtime::{Launch, hide_console},
};

pub const PORT: u16 = 8765;
const MAX_RESTARTS: u32 = 5;

#[derive(Default)]
pub struct Supervisor {
    endpoint: RwLock<Option<Endpoint>>,
    child: Mutex<Option<Child>>,
    shutting_down: AtomicBool,
}

impl Supervisor {
    pub fn endpoint(&self) -> Option<Endpoint> {
        self.endpoint.read().ok().and_then(|e| e.clone())
    }

    /// The endpoint, checked again: a backend the shell only attached to may have been
    /// restarted by someone else with a new token. Used when (re)opening a page.
    pub fn fresh_endpoint(&self, data_dir: &Path) -> Option<Endpoint> {
        if let Some(ep) = self.endpoint()
            && matches!(local_http::get(&ep, "/api/todos"), Ok((200, _)))
        {
            return Some(ep);
        }
        let ep = Self::discover(data_dir)?;
        *self.endpoint.write().unwrap() = Some(ep.clone());
        Some(ep)
    }

    /// Reads run/api.json (written by `linja serve`) and checks that its token works.
    /// A killed backend leaves its api.json behind; while a new backend is starting, the
    /// old file points at the right port with a dead token (2026-11-19), so /api/health
    /// alone is not enough: ask something that needs the token.
    fn discover(data_dir: &Path) -> Option<Endpoint> {
        let raw = std::fs::read_to_string(data_dir.join("run").join("api.json")).ok()?;
        let info: serde_json::Value = serde_json::from_str(&raw).ok()?;
        let ep = Endpoint::from_url(info["url"].as_str()?, info["token"].as_str()?).ok()?;
        match local_http::get(&ep, "/api/todos") {
            Ok((200, _)) => Some(ep),
            _ => None,
        }
    }

    fn spawn(data_dir: &Path, launch: &Launch) -> Result<Child, String> {
        let run_dir = data_dir.join("run");
        std::fs::create_dir_all(&run_dir).map_err(|e| e.to_string())?;
        let log = OpenOptions::new()
            .create(true)
            .append(true)
            .open(run_dir.join("backend.log"))
            .map_err(|e| e.to_string())?;
        let mut cmd = Command::new(&launch.program);
        cmd.args(&launch.args)
            .args(["serve", "--port", &PORT.to_string()])
            .current_dir(&launch.dir)
            .stdin(Stdio::null())
            .stdout(Stdio::from(log.try_clone().map_err(|e| e.to_string())?))
            .stderr(Stdio::from(log));
        if launch.runtime.is_some() {
            cmd.env("LINJA_PACKAGED", "1")
                .env("PYTHONNOUSERSITE", "1") // only what the runtime brings
                .env_remove("PYTHONHOME")
                .env_remove("PYTHONPATH");
        }
        hide_console(&mut cmd);
        cmd.spawn().map_err(|e| {
            format!(
                "could not start {} in {}: {e}",
                launch.program.display(),
                launch.dir.display()
            )
        })
    }

    fn wait_ready(&self, data_dir: &Path, timeout: Duration) -> Option<Endpoint> {
        let start = Instant::now();
        while start.elapsed() < timeout {
            if let Some(ep) = Self::discover(data_dir) {
                return Some(ep);
            }
            thread::sleep(Duration::from_millis(500));
        }
        None
    }

    /// Attach or start. Blocks until the backend answers (or fails).
    pub fn ensure(self: &Arc<Self>, data_dir: &Path, launch: &Launch) -> Result<Endpoint, String> {
        self.shutting_down.store(false, Ordering::SeqCst); // again, after an update that failed
        if let Some(ep) = Self::discover(data_dir) {
            *self.endpoint.write().unwrap() = Some(ep.clone());
            return Ok(ep); // started by someone else: not ours to restart or stop
        }
        let child = Self::spawn(data_dir, launch)?;
        *self.child.lock().unwrap() = Some(child);
        let ep = self
            .wait_ready(data_dir, Duration::from_secs(90))
            .ok_or_else(|| "the backend did not become ready within 90 s".to_string())?;
        *self.endpoint.write().unwrap() = Some(ep.clone());
        Ok(ep)
    }

    /// Restart the backend we own whenever it exits. Calls `on_change(true)` after a
    /// restart (new token) and `on_change(false)` when giving up.
    pub fn guard(
        self: &Arc<Self>,
        data_dir: PathBuf,
        launch: Launch,
        on_change: impl Fn(bool) + Send + 'static,
    ) {
        let me = Arc::clone(self);
        thread::spawn(move || {
            let mut failures = 0u32;
            loop {
                thread::sleep(Duration::from_secs(2));
                if me.shutting_down.load(Ordering::SeqCst) {
                    return;
                }
                let exited = {
                    let mut guard = me.child.lock().unwrap();
                    match guard.as_mut() {
                        None => return, // attached to an external backend
                        Some(child) => matches!(child.try_wait(), Ok(Some(_))),
                    }
                };
                if !exited {
                    continue;
                }
                failures += 1;
                if failures > MAX_RESTARTS {
                    on_change(false);
                    return;
                }
                thread::sleep(Duration::from_secs(2u64.pow(failures.min(5)))); // 2, 4, 8, 16, 32 s
                match Self::spawn(&data_dir, &launch) {
                    Ok(child) => {
                        *me.child.lock().unwrap() = Some(child);
                        if let Some(ep) = me.wait_ready(&data_dir, Duration::from_secs(90)) {
                            *me.endpoint.write().unwrap() = Some(ep);
                            failures = 0;
                            on_change(true);
                        }
                    }
                    Err(_) => continue,
                }
            }
        });
    }

    /// Stop the backend if the shell started it.
    pub fn shutdown(&self) {
        self.shutting_down.store(true, Ordering::SeqCst);
        if let Some(mut child) = self.child.lock().unwrap().take() {
            // `uv run` starts Python as a child process; ending the tree avoids an orphan.
            #[cfg(windows)]
            {
                let _ = Command::new("taskkill")
                    .args(["/PID", &child.id().to_string(), "/T", "/F"])
                    .stdout(Stdio::null())
                    .stderr(Stdio::null())
                    .status();
            }
            #[cfg(unix)]
            stop_gently(&mut child, Duration::from_secs(8));
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}

/// SIGKILL would end `uv run` alone and leave Python behind, so it is asked first: uv forwards
/// SIGTERM to the program it runs, though not SIGKILL (docs.astral.sh/uv, Signal handling), and
/// ends with it. std has no call for SIGTERM; the kill program is part of POSIX.
#[cfg(unix)]
fn stop_gently(child: &mut Child, patience: Duration) {
    let asked = Command::new("kill")
        .args(["-TERM", &child.id().to_string()])
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status();
    if !asked.is_ok_and(|s| s.success()) {
        return;
    }
    let start = Instant::now();
    while start.elapsed() < patience {
        if !matches!(child.try_wait(), Ok(None)) {
            return;
        }
        thread::sleep(Duration::from_millis(50));
    }
}

#[cfg(all(test, unix))]
mod tests {
    use super::*;

    fn sh(script: &str) -> Child {
        let child = Command::new("sh").args(["-c", script]).spawn().unwrap();
        thread::sleep(Duration::from_millis(200)); // until its trap is set
        child
    }

    #[test]
    fn a_program_that_listens_ends_by_itself() {
        let mut child = sh("trap 'exit 7' TERM; while :; do sleep 0.05; done");
        stop_gently(&mut child, Duration::from_secs(5));
        assert_eq!(child.try_wait().unwrap().and_then(|s| s.code()), Some(7));
    }

    #[test]
    fn a_program_that_does_not_listen_is_not_waited_for_forever() {
        let mut child = sh("trap '' TERM; while :; do sleep 0.05; done");
        let start = Instant::now();
        stop_gently(&mut child, Duration::from_millis(300));
        assert!(start.elapsed() < Duration::from_secs(3));
        assert!(child.try_wait().unwrap().is_none());
        child.kill().unwrap();
        child.wait().unwrap();
    }
}

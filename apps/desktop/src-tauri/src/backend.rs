//! Starts and guards the backend (ARCHITECTURE §14). The backend stays independent
//! (rule 8): the shell attaches to one that is already running, and otherwise starts
//! its own (runtime.rs) and restarts it if it dies.

use std::{
    fs::{File, OpenOptions},
    io::{Read, Seek, SeekFrom},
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

const MAX_RESTARTS: u32 = 5;
const READY_WITHIN: Duration = Duration::from_secs(90);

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
        // No port: the backend takes 8765 if it is free and any free port if not, and says which
        // in run/api.json (ARCHITECTURE §13; another program held 8765 on a Mac, 2026-11-26).
        cmd.args(&launch.args)
            .arg("serve")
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

    /// Until the backend we started answers. A backend that ends before that is not waited
    /// for: it either found one already serving this data folder (attach to that one) or failed,
    /// and the reason is the end of its log.
    fn wait_ready(&self, data_dir: &Path, timeout: Duration) -> Result<Endpoint, String> {
        let start = Instant::now();
        while start.elapsed() < timeout {
            if let Some(ep) = Self::discover(data_dir) {
                return Ok(ep);
            }
            let ended = match self.child.lock().unwrap().as_mut() {
                Some(child) => child.try_wait().ok().flatten(),
                None => None,
            };
            if let Some(status) = ended {
                if let Some(ep) = Self::discover(data_dir) {
                    *self.child.lock().unwrap() = None; // someone else's: not ours to restart
                    return Ok(ep);
                }
                return Err(format!(
                    "the backend stopped before it was ready ({status}): {}",
                    log_tail(&data_dir.join("run").join("backend.log"), 600)
                ));
            }
            thread::sleep(Duration::from_millis(300));
        }
        Err(format!(
            "the backend did not become ready within {} s",
            timeout.as_secs()
        ))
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
        let ep = self.wait_ready(data_dir, READY_WITHIN)?;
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
                        match me.wait_ready(&data_dir, READY_WITHIN) {
                            Ok(ep) => {
                                *me.endpoint.write().unwrap() = Some(ep);
                                failures = 0;
                                on_change(true);
                            }
                            Err(err) => eprintln!("[linja] backend: {err}"),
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

/// The last lines of a log, at most `bytes` long: why a backend stopped.
fn log_tail(path: &Path, bytes: u64) -> String {
    let Ok(mut file) = File::open(path) else {
        return "no log".to_string();
    };
    let len = file.metadata().map(|m| m.len()).unwrap_or(0);
    let _ = file.seek(SeekFrom::Start(len.saturating_sub(bytes)));
    let mut raw = Vec::new();
    let _ = file.read_to_end(&mut raw);
    let text = String::from_utf8_lossy(&raw);
    let lines: Vec<&str> = text.lines().filter(|l| !l.trim().is_empty()).collect();
    let keep = &lines[lines.len().saturating_sub(4)..];
    keep.join(" | ")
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

#[cfg(test)]
mod log_tests {
    use super::*;

    #[test]
    fn the_end_of_the_log_says_why() {
        let dir = std::env::temp_dir().join(format!("linja-log-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let log = dir.join("backend.log");
        let mut text = "earlier line\n".repeat(200);
        text.push_str("\nPort 8765 cannot be used (address in use).\n");
        std::fs::write(&log, text).unwrap();
        let tail = log_tail(&log, 200);
        assert!(tail.ends_with("Port 8765 cannot be used (address in use)."));
        assert!(tail.len() < 200);
        assert_eq!(log_tail(&dir.join("missing.log"), 200), "no log");
        let _ = std::fs::remove_dir_all(&dir);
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

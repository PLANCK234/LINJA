//! One shell at a time (ARCHITECTURE §14). Opening LINJA again while it runs shows the
//! Dashboard of the running one instead of starting a second tray, pet and backend.
//!
//! The lock is an operating-system file lock (std `File::try_lock`): it is released
//! however the shell ends, so a leftover file never blocks the next start.

use std::{
    fs::{File, OpenOptions, TryLockError},
    path::{Path, PathBuf},
    thread,
    time::Duration,
};

fn run_dir(data_dir: &Path) -> PathBuf {
    data_dir.join("run")
}

fn show_request(data_dir: &Path) -> PathBuf {
    run_dir(data_dir).join("show-request")
}

pub enum Start {
    /// This is the only shell; keep the lock (if any) alive for the whole run.
    Only(Option<File>),
    AlreadyRunning,
}

pub fn claim(data_dir: &Path) -> Start {
    let _ = std::fs::create_dir_all(run_dir(data_dir));
    let Ok(file) = OpenOptions::new()
        .create(true)
        .truncate(false)
        .write(true)
        .open(run_dir(data_dir).join("shell.lock"))
    else {
        return Start::Only(None); // cannot tell: better to start than to refuse
    };
    match file.try_lock() {
        Ok(()) => Start::Only(Some(file)),
        Err(TryLockError::WouldBlock) => Start::AlreadyRunning,
        Err(TryLockError::Error(_)) => Start::Only(None),
    }
}

/// Ask the running shell to show its Dashboard.
pub fn ask_running_shell_to_show(data_dir: &Path) {
    let _ = std::fs::write(show_request(data_dir), b"show");
}

/// In the running shell: call `show` whenever a second start asked for it.
pub fn watch_show_requests(data_dir: PathBuf, show: impl Fn() + Send + 'static) {
    let path = show_request(&data_dir);
    let _ = std::fs::remove_file(&path); // a request from before this start is stale
    thread::spawn(move || {
        loop {
            thread::sleep(Duration::from_millis(500));
            if std::fs::remove_file(&path).is_ok() {
                show();
            }
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_second_claim_is_refused_until_the_first_ends() {
        let dir = std::env::temp_dir().join(format!("linja-instance-{}", std::process::id()));
        let first = claim(&dir);
        assert!(matches!(first, Start::Only(Some(_))), "first start");
        assert!(
            matches!(claim(&dir), Start::AlreadyRunning),
            "second start while the first runs"
        );
        drop(first);
        assert!(
            matches!(claim(&dir), Start::Only(Some(_))),
            "free again once the first ends"
        );
        let _ = std::fs::remove_dir_all(&dir);
    }
}

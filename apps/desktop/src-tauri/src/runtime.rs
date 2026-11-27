//! How the backend is started (ARCHITECTURE §14.1). An installed LINJA carries its own
//! Python in one archive, unpacked once per version into the data directory; a development
//! build uses `uv run linja serve`.

use std::{
    path::{Path, PathBuf},
    process::{Command, Stdio},
};

use tauri::{AppHandle, Manager, path::BaseDirectory};

use crate::support::backend_dir;

#[derive(Clone, Debug, PartialEq)]
pub struct Launch {
    pub program: PathBuf,
    pub args: Vec<String>,
    pub dir: PathBuf,
    /// The unpacked runtime this starts; None in development.
    pub runtime: Option<PathBuf>,
}

impl Launch {
    fn development() -> Self {
        Self {
            program: "uv".into(),
            args: vec!["run".into(), "linja".into()],
            dir: backend_dir(),
            runtime: None,
        }
    }

    fn packaged(root: PathBuf) -> Self {
        let python = if cfg!(windows) {
            root.join("python").join("python.exe")
        } else {
            root.join("python").join("bin").join("python3")
        };
        Self {
            program: python,
            args: vec!["-m".into(), "linja".into()],
            dir: root.join("backend"),
            runtime: Some(root),
        }
    }
}

fn archive_name() -> String {
    format!(
        "linja-runtime-{}-{}.tar.gz",
        std::env::consts::OS,
        std::env::consts::ARCH
    )
}

/// What to start. Unpacks the runtime when this version has not run here before.
pub fn prepare(app: &AppHandle, data_dir: &Path) -> Result<Launch, String> {
    if std::env::var_os("LINJA_BACKEND_DIR").is_some() {
        return Ok(Launch::development());
    }
    let archive = app
        .path()
        .resolve(
            PathBuf::from("runtime").join(archive_name()),
            BaseDirectory::Resource,
        )
        .ok()
        .filter(|p| p.is_file());
    let Some(archive) = archive else {
        // A debug build keeps its resources elsewhere; an installed one without its runtime
        // is broken, and looking for a source tree would only hide that.
        return if cfg!(debug_assertions) || backend_dir().is_dir() {
            Ok(Launch::development())
        } else {
            Err(format!(
                "this LINJA was built without its runtime ({})",
                archive_name()
            ))
        };
    };
    let version = app.package_info().version.to_string();
    unpack(&archive, data_dir, &version).map(Launch::packaged)
}

fn runtimes(data_dir: &Path) -> PathBuf {
    data_dir.join("runtime")
}

/// `<data dir>/runtime/<version>-<archive size>`: complete or absent, never half there.
fn unpack(archive: &Path, data_dir: &Path, version: &str) -> Result<PathBuf, String> {
    let size = archive.metadata().map_err(|e| e.to_string())?.len();
    let base = runtimes(data_dir);
    let target = base.join(format!("{version}-{size}"));
    if target.is_dir() {
        return Ok(target);
    }
    std::fs::create_dir_all(&base).map_err(|e| format!("{}: {e}", base.display()))?;
    let partial = base.join(format!(".unpacking-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&partial);
    std::fs::create_dir_all(&partial).map_err(|e| format!("{}: {e}", partial.display()))?;
    let done = extract(archive, &partial)
        .and_then(|()| std::fs::rename(&partial, &target).map_err(|e| e.to_string()));
    if let Err(err) = done {
        let _ = std::fs::remove_dir_all(&partial);
        return Err(format!("could not unpack the runtime: {err}"));
    }
    Ok(target)
}

/// With the system's own tar: part of macOS, Linux and Windows 10 1803 and later.
fn extract(archive: &Path, into: &Path) -> Result<(), String> {
    let tar = if cfg!(windows) {
        // Not whatever `tar` comes first on PATH: Git's takes "C:" for a remote host.
        std::env::var_os("SystemRoot")
            .map(PathBuf::from)
            .unwrap_or_else(|| PathBuf::from(r"C:\Windows"))
            .join("System32")
            .join("tar.exe")
    } else {
        PathBuf::from("tar")
    };
    let mut cmd = Command::new(&tar);
    cmd.arg("-xzf").arg(archive).arg("-C").arg(into);
    cmd.stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::piped());
    hide_console(&mut cmd);
    let out = cmd
        .output()
        .map_err(|e| format!("{}: {e}", tar.display()))?;
    if out.status.success() {
        Ok(())
    } else {
        let text = String::from_utf8_lossy(&out.stderr);
        Err(text.chars().take(300).collect())
    }
}

pub fn hide_console(cmd: &mut Command) {
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000; // no console window flashing up
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    #[cfg(not(windows))]
    let _ = cmd;
}

/// Earlier versions' runtimes, once the new one has answered. What is still in use stays
/// until the next start.
pub fn remove_others(data_dir: &Path, keep: &Path) {
    let Ok(entries) = std::fs::read_dir(runtimes(data_dir)) else {
        return;
    };
    for path in entries.flatten().map(|e| e.path()) {
        if path != keep && path.is_dir() {
            let _ = std::fs::remove_dir_all(&path);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn scratch(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("linja-rt-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    /// An archive with one file, made by the same tar.
    fn archive(dir: &Path, text: &str) -> PathBuf {
        let src = dir.join("src");
        std::fs::create_dir_all(src.join("backend")).unwrap();
        std::fs::write(src.join("backend").join("hello.txt"), text).unwrap();
        let file = dir.join("a.tar.gz");
        let tar = if cfg!(windows) {
            r"C:\Windows\System32\tar.exe"
        } else {
            "tar"
        };
        let ok = Command::new(tar)
            .arg("-czf")
            .arg(&file)
            .arg("-C")
            .arg(&src)
            .arg("backend")
            .status()
            .unwrap();
        assert!(ok.success());
        file
    }

    #[test]
    fn a_version_is_unpacked_once_and_older_ones_go() {
        let dir = scratch("once");
        let data = dir.join("data with space");
        let a = archive(&dir, "one");
        let first = unpack(&a, &data, "1.0.0").unwrap();
        assert_eq!(
            std::fs::read_to_string(first.join("backend").join("hello.txt")).unwrap(),
            "one"
        );
        std::fs::write(first.join("mark"), "kept").unwrap();
        assert_eq!(unpack(&a, &data, "1.0.0").unwrap(), first);
        assert!(first.join("mark").is_file(), "not unpacked again");
        let second = unpack(&a, &data, "1.1.0").unwrap();
        remove_others(&data, &second);
        assert!(second.is_dir() && !first.exists());
        std::fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn a_broken_archive_leaves_nothing_behind() {
        let dir = scratch("broken");
        let file = dir.join("b.tar.gz");
        std::fs::write(&file, "not an archive").unwrap();
        let data = dir.join("data");
        assert!(unpack(&file, &data, "1.0.0").is_err());
        assert_eq!(std::fs::read_dir(runtimes(&data)).unwrap().count(), 0);
        std::fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn the_packaged_backend_is_started_by_its_own_python() {
        let l = Launch::packaged(PathBuf::from("rt"));
        assert!(l.program.starts_with("rt") && l.dir == Path::new("rt").join("backend"));
        assert_eq!(l.args, ["-m", "linja"]);
        assert_eq!(Launch::development().program, Path::new("uv"));
    }
}

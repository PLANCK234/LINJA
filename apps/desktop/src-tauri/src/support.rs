//! Paths and user-facing copy for the shell.

use std::{
    collections::HashMap,
    path::{Path, PathBuf},
    sync::{
        OnceLock,
        atomic::{AtomicBool, Ordering},
    },
};

/// Same data directory as the Python backend (`linja.settings.config.data_dir`), so the
/// shell finds run/api.json written by `linja serve`. LINJA_HOME overrides it.
pub fn data_dir() -> PathBuf {
    if let Ok(home) = std::env::var("LINJA_HOME")
        && !home.is_empty()
    {
        return PathBuf::from(home);
    }
    let user_home = std::env::var_os("USERPROFILE")
        .or_else(|| std::env::var_os("HOME"))
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("."));
    if cfg!(target_os = "windows") {
        std::env::var_os("APPDATA")
            .map(PathBuf::from)
            .unwrap_or_else(|| user_home.join("AppData").join("Roaming"))
            .join("LINJA")
    } else if cfg!(target_os = "macos") {
        user_home
            .join("Library")
            .join("Application Support")
            .join("LINJA")
    } else {
        std::env::var_os("XDG_DATA_HOME")
            .map(PathBuf::from)
            .unwrap_or_else(|| user_home.join(".local").join("share"))
            .join("linja")
    }
}

/// The backend project to start with `uv run linja serve` during development.
/// LINJA_BACKEND_DIR overrides it; installed builds have their own runtime (runtime.rs).
pub fn backend_dir() -> PathBuf {
    std::env::var_os("LINJA_BACKEND_DIR")
        .map(PathBuf::from)
        .unwrap_or_else(|| {
            PathBuf::from(env!("CARGO_MANIFEST_DIR"))
                .join("..")
                .join("..")
                .join("..")
                .join("backend")
        })
}

static CHINESE: AtomicBool = AtomicBool::new(false);

/// The language in the backend's settings (`ui.language`); English unless it says Chinese.
pub fn language_in(config: &Path) -> bool {
    std::fs::read_to_string(config)
        .ok()
        .and_then(|text| serde_json::from_str::<serde_json::Value>(&text).ok())
        .is_some_and(|v| v["ui"]["language"] == "zh")
}

/// Read the language again: at start, and when the backend says it changed.
pub fn load_language() {
    CHINESE.store(
        language_in(&data_dir().join("config.json")),
        Ordering::Relaxed,
    );
}

type Catalog = HashMap<String, String>;

/// All copy lives in i18n/en.json and i18n/zh-CN.json (AGENTS.md code rules, DESIGN.md §8).
pub fn t(key: &str) -> String {
    static CATALOGS: OnceLock<[Catalog; 2]> = OnceLock::new();
    let catalogs = CATALOGS.get_or_init(|| {
        [
            serde_json::from_str(include_str!("../i18n/en.json"))
                .expect("i18n/en.json is valid JSON"),
            serde_json::from_str(include_str!("../i18n/zh-CN.json"))
                .expect("i18n/zh-CN.json is valid JSON"),
        ]
    });
    catalogs[usize::from(CHINESE.load(Ordering::Relaxed))]
        .get(key)
        .cloned()
        .unwrap_or_else(|| key.to_string())
}

pub fn t_with(key: &str, params: &[(&str, &str)]) -> String {
    params.iter().fold(t(key), |text, (name, value)| {
        text.replace(&format!("{{{name}}}"), value)
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn copy_follows_design_rules() {
        let en: Catalog = serde_json::from_str(include_str!("../i18n/en.json")).unwrap();
        let zh: Catalog = serde_json::from_str(include_str!("../i18n/zh-CN.json")).unwrap();
        for (key, text) in en.iter().chain(&zh) {
            assert!(
                !text.contains('!') && !text.contains('！'),
                "{key}: no exclamation marks (DESIGN §8)"
            );
        }
        assert!(en.keys().all(|k| zh.contains_key(k)) && en.len() == zh.len());
    }

    #[test]
    fn language_comes_from_the_settings_file() {
        let file = std::env::temp_dir().join(format!("linja-lang-{}.json", std::process::id()));
        assert!(!language_in(&file)); // no settings yet: English
        std::fs::write(&file, r#"{"ui": {"language": "zh"}}"#).unwrap();
        assert!(language_in(&file));
        std::fs::write(&file, r#"{"ui": {"language": "en"}}"#).unwrap();
        assert!(!language_in(&file));
        std::fs::remove_file(&file).unwrap();
    }

    #[test]
    fn placeholders_are_filled() {
        assert!(!t_with("notify.canvas_connected", &[("n", "7")]).contains("{n}"));
    }
}

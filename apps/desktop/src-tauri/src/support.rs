//! Paths and user-facing copy for the shell.

use std::{collections::HashMap, path::PathBuf, sync::OnceLock};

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
/// LINJA_BACKEND_DIR overrides it; packaged builds will ship their own runtime (M5).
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

/// All Chinese copy lives in i18n/zh-CN.json (AGENTS.md code rules, DESIGN.md §8).
pub fn t(key: &str) -> String {
    static CATALOG: OnceLock<HashMap<String, String>> = OnceLock::new();
    let catalog = CATALOG.get_or_init(|| {
        serde_json::from_str(include_str!("../i18n/zh-CN.json"))
            .expect("i18n/zh-CN.json is valid JSON")
    });
    catalog.get(key).cloned().unwrap_or_else(|| key.to_string())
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
        let raw: HashMap<String, String> =
            serde_json::from_str(include_str!("../i18n/zh-CN.json")).unwrap();
        for (key, text) in raw {
            assert!(
                !text.contains('!') && !text.contains('！'),
                "{key}: no exclamation marks (DESIGN §8)"
            );
        }
    }

    #[test]
    fn placeholders_are_filled() {
        assert!(!t_with("notify.canvas_connected", &[("n", "7")]).contains("{n}"));
    }
}

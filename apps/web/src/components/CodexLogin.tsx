import { useEffect, useRef, useState } from "react";
import { api, type BackendInfo } from "../api";
import { t } from "../i18n";

/* The Codex CLI, ready or not, with what to do next on the spot (REQUIREMENTS §7, 2026-11-26):
 * signing in is a click and a browser page, never a command typed in a terminal. */

const ABOUT = "https://github.com/openai/codex";

export function CodexCard({ b, onReady }: { b: BackendInfo; onReady: () => void }) {
  const [waiting, setWaiting] = useState(false);
  const [url, setUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const ready = useRef(onReady); // the page's reload changes with every render; the timer keeps going
  ready.current = onReady;

  // While the student signs in in the browser, look every few seconds; stop after ten minutes.
  useEffect(() => {
    if (!waiting || b.logged_in) return;
    const started = Date.now();
    const timer = window.setInterval(() => {
      if (Date.now() - started > 10 * 60 * 1000) {
        window.clearInterval(timer);
        setWaiting(false);
        return;
      }
      ready.current();
    }, 3000);
    return () => window.clearInterval(timer);
  }, [waiting, b.logged_in]);

  const signIn = async () => {
    setError(null);
    try {
      const r = await api.codexLogin();
      setUrl(r.url);
      setWaiting(true);
    } catch (e) {
      setError(t("error.generic", { detail: e instanceof Error ? e.message : String(e) }));
    }
  };

  return (
    <div className="card stack stack-tight" data-outline={t("outline.codex")}>
      <div className="card-row">
        <strong>Codex</strong>
        <span className={b.logged_in ? "status status-done" : "attention"}>
          {!b.installed ? t("welcome.ai.missing") : b.logged_in ? t("welcome.ai.ready") : t("codex.notSignedIn")}
        </span>
      </div>
      <span className="muted small">{t("ai.how.codex")}</span>
      {!b.installed && b.desktop_app && (
        <p className="attention small">{t("codex.desktopOnly")}</p>
      )}
      {!b.installed && (
        <p className="muted small">
          {t("codex.about")}{" "}
          <a href={ABOUT} target="_blank" rel="noreferrer">
            {t("codex.aboutLink")}
          </a>
        </p>
      )}
      {b.installed && !b.logged_in && (
        <>
          <div className="card-row">
            <button className="button button-primary" type="button" disabled={waiting} onClick={() => void signIn()}>
              {t("codex.signIn")}
            </button>
          </div>
          {waiting && (
            <p className="muted small" role="status">
              {t("codex.waiting")}{" "}
              {url && (
                <a href={url} target="_blank" rel="noreferrer">
                  {t("codex.openPage")}
                </a>
              )}
            </p>
          )}
          {error && <p role="status">{error}</p>}
        </>
      )}
    </div>
  );
}

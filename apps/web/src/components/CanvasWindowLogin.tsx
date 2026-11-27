import { useState } from "react";
import { api, inShell } from "../api";
import { t } from "../i18n";

/** Log in to Canvas in LINJA's own browser window (REQUIREMENTS §5, L2): the shell
 * opens the school's login page and stores the session itself, so nothing is pasted.
 * Only shown inside the desktop shell; a plain browser cannot open that window. */
export function CanvasWindowLogin({ url, onStarted }: { url: string; onStarted?: () => void }) {
  const [note, setNote] = useState<string | null>(null);
  if (!inShell()) return null;
  const start = async () => {
    try {
      if (url) await api.updateSettings({ "canvas.base_url": url, "canvas.auth": "cookie" });
      setNote(t("login.window.opened"));
      onStarted?.();
      // The shell intercepts this address and opens the Canvas window.
      window.location.href = "linja://canvas-login";
    } catch (e) {
      setNote(t("error.generic", { detail: e instanceof Error ? e.message : String(e) }));
    }
  };
  return (
    <div className="login-window">
      <button className="button button-primary button-large" type="button" disabled={!url} onClick={() => void start()}>
        {t("login.window.button")}
      </button>
      <span className="muted small">{note ?? t("login.window.hint")}</span>
    </div>
  );
}

import { useEffect } from "react";
import { inShell } from "../api";
import { t } from "../i18n";

const RECONNECT_KEY = "linja-reconnect";
const RECONNECT_EVERY_MS = 15_000;

/** In the desktop shell a dead token means the backend restarted or the page was opened
 * with an old one: ask the shell to open this route again with its current token
 * (ARCHITECTURE §14). Once per 15 s, so a real outage does not bounce the page. */
function useShellReconnect(on: boolean): void {
  useEffect(() => {
    if (!on) return;
    let last = 0;
    try {
      last = Number(sessionStorage.getItem(RECONNECT_KEY) ?? 0);
      if (Date.now() - last < RECONNECT_EVERY_MS) return;
      sessionStorage.setItem(RECONNECT_KEY, String(Date.now()));
    } catch {
      /* no storage: still try once for this page */
    }
    const route = window.location.hash.replace(/^#/, "").split("?")[0] || "/";
    window.location.href = `linja://open${route}`;
  }, [on]);
}

/** Loading / error states. Loading text appears only after 400 ms (DESIGN.md §7). */
export function Feedback({ error, authError }: { error: string | null; authError: boolean }) {
  const shell = authError && inShell();
  useShellReconnect(shell);
  if (authError) return <p className="notice">{t(shell ? "error.authShell" : "error.auth")}</p>;
  if (error) return <p className="notice urgent">{t("error.generic", { detail: error })}</p>;
  return <p className="loading">{t("loading")}</p>;
}

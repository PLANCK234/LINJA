import { useEffect, useRef, useState } from "react";
import { api, type School } from "../api";
import { t } from "../i18n";

/* The school's Canvas address, with a note on what to type and a search by the school's name
 * (DESIGN Canvas 地址): the first-run guide and Settings share it. */

type Found = { q: string; schools: School[]; tried: string[]; failed: boolean };

export function CanvasUrlField({ value, onChange }: { value: string; onChange: (url: string) => void }) {
  const [q, setQ] = useState("");
  const [typing, setTyping] = useState(false); // an input method is still composing the words
  const [found, setFound] = useState<Found | null>(null);
  const [busy, setBusy] = useState(false);
  const latest = useRef("");

  useEffect(() => {
    const term = q.trim();
    latest.current = term;
    if (term.length < 2 || typing) {
      if (term.length < 2) setFound(null);
      return;
    }
    // Searched once the student pauses, not on every letter.
    const timer = window.setTimeout(() => {
      setBusy(true);
      api
        .canvasSchools(term)
        .then((r) => latest.current === term && setFound({ q: term, schools: r.schools, tried: r.tried, failed: false }))
        .catch(() => latest.current === term && setFound({ q: term, schools: [], tried: [], failed: true }))
        .finally(() => latest.current === term && setBusy(false));
    }, 600);
    return () => window.clearTimeout(timer);
  }, [q, typing]);

  return (
    <div className="canvas-url">
      <label className="field">
        {t("settings.canvasUrl")}
        <input className="input" type="url" value={value} placeholder="https://school.instructure.com" onChange={(e) => onChange(e.target.value)} />
        <span className="muted small">{t("canvasUrl.hint")}</span>
      </label>
      <label className="field">
        {t("canvasUrl.search")}
        <input
          className="input"
          type="search"
          value={q}
          placeholder={t("canvasUrl.searchPlaceholder")}
          onChange={(e) => setQ(e.target.value)}
          onCompositionStart={() => setTyping(true)}
          onCompositionEnd={() => setTyping(false)}
        />
      </label>
      <div className="school-results" role="status" aria-live="polite">
        {busy && <p className="muted small">{t("canvasUrl.searching")}</p>}
        {!busy && found && found.schools.length > 0 && (
          <ul className="school-list">
            {found.schools.map((s) => (
              <li key={`${s.name} ${s.url}`}>
                <button type="button" className="school-pick" aria-pressed={value === s.url} onClick={() => onChange(s.url)}>
                  <span>{s.name}</span>
                  <span className="muted small mono">{s.url.replace(/^https:\/\//, "")}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
        {!busy && found && found.tried.length > 0 && (
          <p className="muted small">{t("canvasUrl.tried", { names: found.tried.join(" / ") })}</p>
        )}
        {!busy && found && found.schools.length === 0 && (
          <p className="muted small">{t(found.failed ? "canvasUrl.failed" : "canvasUrl.none")}</p>
        )}
        <p className="muted small">{t("canvasUrl.privacy")}</p>
      </div>
    </div>
  );
}

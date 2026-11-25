import { useEffect, useState } from "react";
import { api, type SyncStatus } from "../api";
import { t } from "../i18n";
import { useData } from "../useData";
import { OpenFolder } from "./OpenFolder";

function size(bytes: number): string {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  if (bytes < 1024 ** 3) return `${Math.round(bytes / 1024 / 1024)} MB`;
  return `${Math.round(bytes / 1024 ** 3)} GB`;
}

/** The first download of the course material (REQUIREMENTS §8.3): says what comes down and
 * where, starts only when the student says so, then shows how far it is. */
export function FirstSync({ onLater, onStarted }: { onLater?: () => void; onStarted?: () => void }) {
  const { data, reload } = useData(api.syncStatus, []);
  const [started, setStarted] = useState(false);
  const running = data?.running ?? false;
  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(reload, 1000);
    return () => window.clearInterval(timer);
  }, [running, reload]);
  useEffect(() => {
    if (running) setStarted(true);
  }, [running]);

  if (!data) return null;
  if (running) return <Running s={data} />;
  if (started && data.last.ok) return <Finished s={data} onClose={() => setStarted(false)} />;
  if (!data.first) return null;
  if (!data.logged_in)
    return onLater ? (
      <div className="card stack">
        <p className="muted">{t("firstSync.waiting")}</p>
        <div>
          <button className="button" type="button" onClick={onLater}>
            {t("firstSync.later")}
          </button>
        </div>
      </div>
    ) : null;
  return (
    <Ask
      s={data}
      onLater={onLater}
      onGo={() => {
        setStarted(true);
        reload();
        onStarted?.();
      }}
    />
  );
}

function Ask({ s, onGo, onLater }: { s: SyncStatus; onGo: () => void; onLater?: () => void }) {
  const known = s.choices.some((c) => c.path === s.workspace) || s.choices.length === 0;
  const [place, setPlace] = useState(s.workspace);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const go = () => {
    setBusy(true);
    setProblem(null);
    api
      .startSync(s.choices.length > 0 ? place : "")
      .then(onGo)
      .catch((e: unknown) => setProblem(t("error.generic", { detail: e instanceof Error ? e.message : String(e) })))
      .finally(() => setBusy(false));
  };
  const choices = known ? s.choices : [{ path: s.workspace, free: null }, ...s.choices];
  return (
    <section className="card stack" aria-labelledby="first-sync">
      <h2 id="first-sync">{t("firstSync.title")}</h2>
      <p>{t("firstSync.body")}</p>
      <ul className="first-sync-list">
        <li>{t("firstSync.now")}</li>
        <li>{t("firstSync.listed", { mb: s.max_file_mb })}</li>
        <li>{s.interval_hours > 0 ? t("firstSync.after", { h: s.interval_hours }) : t("firstSync.manual")}</li>
        <li>{t("firstSync.private")}</li>
      </ul>
      {choices.length > 0 ? (
        <fieldset className="field">
          <legend>{t("firstSync.where")}</legend>
          {choices.map((c) => (
            <label key={c.path}>
              <input type="radio" name="workspace" checked={place === c.path} onChange={() => setPlace(c.path)} />{" "}
              <span className="mono">{c.path}</span>
              {c.free !== null && <span className="muted small"> {t("firstSync.free", { size: size(c.free) })}</span>}
            </label>
          ))}
          <details>
            <summary className="muted small">{t("firstSync.other")}</summary>
            <input className="input mono" value={place} aria-label={t("firstSync.other")} onChange={(e) => setPlace(e.target.value)} />
          </details>
        </fieldset>
      ) : (
        <p className="muted mono small">{s.workspace}</p>
      )}
      {s.last.ok === false && <p className="attention">{s.last.auth ? t("firstSync.auth") : t("firstSync.failed", { detail: s.last.error ?? "" })}</p>}
      {problem && (
        <p className="attention" role="status">
          {problem}
        </p>
      )}
      <div className="card-row">
        <button className="button button-primary button-large" type="button" disabled={busy || !place.trim()} onClick={go}>
          {s.last.ok === false ? t("firstSync.retry") : t("firstSync.go")}
        </button>
        {onLater && (
          <button className="button" type="button" onClick={onLater}>
            {t("firstSync.later")}
          </button>
        )}
      </div>
    </section>
  );
}

function Running({ s }: { s: SyncStatus }) {
  const p = s.progress;
  const part = p.total > 0 ? Math.max(0.03, (p.index - 0.5) / p.total) : 0.03;
  return (
    <section className="card stack stack-tight" aria-live="polite">
      <strong>{t("firstSync.running")}</strong>
      <div className="progress" role="progressbar" aria-valuemin={0} aria-valuemax={p.total || 1} aria-valuenow={p.index}>
        <span style={{ width: `${Math.round(part * 100)}%` }} />
      </div>
      <span className="muted small">
        {p.course ? t("firstSync.course", { n: p.index, total: p.total, course: p.course }) : t("firstSync.listing")}
        {p.files > 0 && ` · ${t("firstSync.files", { n: p.files, size: size(p.bytes) })}`}
      </span>
      {p.last_file && <span className="muted small">{p.last_file}</span>}
      <span className="muted small">{t("firstSync.background")}</span>
    </section>
  );
}

function Finished({ s, onClose }: { s: SyncStatus; onClose: () => void }) {
  return (
    <section className="card stack stack-tight" aria-live="polite">
      <div className="card-row">
        <strong>{t("firstSync.done", { n: s.progress.files, size: size(s.progress.bytes), courses: s.progress.total })}</strong>
        <OpenFolder kind="term" id={0} label={t("term.open")} />
      </div>
      {s.shortcut && <span className="muted small">{t("firstSync.shortcut")}</span>}
      {(s.last.problems ?? 0) > 0 && <span className="muted small">{t("firstSync.problems", { n: s.last.problems ?? 0 })}</span>}
      <div>
        <button className="button" type="button" onClick={onClose}>
          {t("firstSync.close")}
        </button>
      </div>
    </section>
  );
}

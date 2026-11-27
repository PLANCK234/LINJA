import { useEffect, useState } from "react";
import { api, inShell, type UpdateInfo } from "../api";
import { t } from "../i18n";
import { useData } from "../useData";

const BUSY = new Set(["checking", "downloading", "installing"]);

function useUpdate() {
  const { data, reload } = useData(api.update, []);
  const busy = data ? BUSY.has(data.state) : false;
  useEffect(() => {
    if (!busy) return;
    const timer = window.setInterval(reload, 1000);
    return () => window.clearInterval(timer);
  }, [busy, reload]);
  return { data, reload };
}

/** The shell does the work; the page only asks (ARCHITECTURE §14.1). */
function ask(what: "check" | "install", then: () => void) {
  window.location.href = `linja://update/${what}`;
  window.setTimeout(then, 600);
}

/** On Today, only when there is something to do (REQUIREMENTS §9.1). */
export function UpdateBanner() {
  const { data, reload } = useUpdate();
  const [later, setLater] = useState("");
  if (!data || !inShell() || !["available", "downloading", "installing", "failed"].includes(data.state)) return null;
  if (!data.version || later === data.version) return null;
  return (
    <section className="card stack stack-tight" aria-live="polite">
      <UpdateBody u={data} reload={reload} onLater={() => setLater(data.version)} />
    </section>
  );
}

function UpdateBody({ u, reload, onLater }: { u: UpdateInfo; reload: () => void; onLater?: () => void }) {
  if (u.state === "downloading" || u.state === "installing")
    return (
      <>
        <strong>{u.state === "downloading" ? t("update.downloading", { version: u.version, n: u.percent }) : t("update.installing")}</strong>
        <div className="progress" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={u.percent}>
          <span style={{ width: `${u.state === "installing" ? 100 : u.percent}%` }} />
        </div>
      </>
    );
  return (
    <>
      <strong>{t("update.available", { version: u.version, current: u.current })}</strong>
      {u.notes && <p className="update-notes">{u.notes}</p>}
      {u.state === "failed" && <p className="attention">{t("update.failed", { detail: u.error })}</p>}
      {u.running > 0 && u.can_install && <p className="attention">{t("update.running", { n: u.running })}</p>}
      <div className="card-row">
        {u.can_install ? (
          <button className="button button-primary" type="button" onClick={() => ask("install", reload)}>
            {u.state === "failed" ? t("update.retry") : t("update.install")}
          </button>
        ) : (
          <a className="button button-primary" href={u.page} target="_blank" rel="noreferrer">
            {t("update.page")}
          </a>
        )}
        {onLater && (
          <button className="button" type="button" onClick={onLater}>
            {t("update.later")}
          </button>
        )}
      </div>
      {u.can_install && <span className="muted small">{t("update.safe")}</span>}
    </>
  );
}

/** Settings: the version, the check, and whether LINJA looks by itself. */
export function UpdateSection({ auto, onAuto }: { auto: boolean; onAuto: () => void }) {
  const { data, reload } = useUpdate();
  if (!data) return null;
  const offered = data.version !== "" && ["available", "downloading", "installing", "failed"].includes(data.state);
  const note =
    data.state === "latest"
      ? t("update.latest")
      : data.state === "checking"
        ? t("update.checking")
        : data.state === "failed" && !offered
          ? t("update.checkFailed", { detail: data.error })
          : data.state === "unsupported"
            ? t("update.unsupported")
            : "";
  return (
    <section className="section" aria-labelledby="update">
      <h2 id="update">{t("update.title")}</h2>
      <div className="card stack stack-tight">
        <div className="card-row">
          <span>{t("update.current", { version: data.current })}</span>
          {inShell() && data.state !== "unsupported" && (
            <button className="button" type="button" disabled={BUSY.has(data.state)} onClick={() => ask("check", reload)}>
              {t("update.check")}
            </button>
          )}
        </div>
        {note && (
          <span className="muted small" role="status">
            {note}
          </span>
        )}
        {offered && <UpdateBody u={data} reload={reload} />}
        <label className="check-row">
          <input type="checkbox" checked={auto} onChange={onAuto} />
          <span className="stack stack-tight">
            <span>{t("update.auto")}</span>
            <span className="muted small">{t("update.autoHint")}</span>
          </span>
        </label>
      </div>
    </section>
  );
}

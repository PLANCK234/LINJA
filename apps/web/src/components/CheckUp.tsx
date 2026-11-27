import { useEffect, useState } from "react";
import { api, type AiCheck } from "../api";
import { t } from "../i18n";

/* "完整检查" (REQUIREMENTS §7 模型体检): LINJA's own tasks on one AI, item by item, with time,
 * tokens and the reason of a failure. The calls are real; the button says so. */
export function CheckUp({ kind }: { kind: string }) {
  const [state, setState] = useState<AiCheck | null>(null);
  const [note, setNote] = useState<string | null>(null);
  useEffect(() => {
    void api.aiCheckState(kind).then(setState).catch(() => undefined);
  }, [kind]);
  useEffect(() => {
    if (!state?.running) return undefined;
    const timer = window.setInterval(() => void api.aiCheckState(kind).then(setState).catch(() => undefined), 2000);
    return () => window.clearInterval(timer);
  }, [kind, state?.running]);
  const start = () => {
    setNote(null);
    void api.aiCheck(kind).then(setState, (e: unknown) => setNote(t("error.generic", { detail: e instanceof Error ? e.message : String(e) })));
  };
  const report = state?.report;
  return (
    <div className="stack stack-tight check-up">
      <div className="card-row">
        <button className="button" type="button" disabled={Boolean(state?.running)} onClick={start}>
          {state?.running ? t("check.running") : t("check.start")}
        </button>
        <span className="muted small">{t("check.hint")}</span>
      </div>
      {report?.error && <p className="pet-wrong small">{report.error}</p>}
      {report && report.items.length > 0 && (
        <ul className="check-items">
          {report.items.map((i) => (
            <li key={i.id} className={i.ok ? "is-ok" : "is-failed"}>
              <span className={i.ok ? "status status-done" : "status status-urgent"}>{i.ok ? t("check.ok") : t("check.failed")}</span>
              <strong>{t(`check.item.${i.id}`)}</strong>
              <span className="muted small">
                {i.seconds.toFixed(1)} s{i.tokens ? ` · ${i.tokens} tokens` : ""}
              </span>
              <span className="small check-detail">{i.detail}</span>
            </li>
          ))}
        </ul>
      )}
      {note && <p role="status" className="small">{note}</p>}
    </div>
  );
}

import { useState } from "react";
import { api } from "../api";
import { StateBadge } from "../components/Status";
import { localTime, t } from "../i18n";
import { useData } from "../useData";
import { useFlip } from "../useFlip";
import { Feedback } from "./Feedback";
import { dueClass } from "./Today";

export function AssignmentsPage() {
  const [all, setAll] = useState(false);
  const { data, error, authError } = useData(() => api.assignments(all), [all]);
  const list = useFlip<HTMLDivElement>(data?.map((a) => a.id).join());
  if (!data) return <Feedback error={error} authError={authError} />;
  return (
    <div>
      <div className="card-row">
        <h1>{t("assignments.title")}</h1>
        {/* REQUIREMENTS §4.6.1: past and offline-only assignments are hidden unless asked for. */}
        <div className="segmented" role="group" aria-label={t("assignments.filter")}>
          <button type="button" aria-pressed={!all} onClick={() => setAll(false)}>
            {t("assignments.active")}
          </button>
          <button type="button" aria-pressed={all} onClick={() => setAll(true)}>
            {t("assignments.all")}
          </button>
        </div>
      </div>
      {data.length === 0 ? (
        <p className="muted section">{t("assignments.empty")}</p>
      ) : (
        <div className="group section flip-list" ref={list}>
          {data.map((a) => (
            <a key={a.id} data-flip={a.id} className="row" href={`#/assignments/${a.id}`}>
              <div className="row-main">
                <span className={a.active === false ? "muted" : undefined}>{a.title}</span>
                <span className="row-meta">
                  {a.active === false && `${t("assignments.inactive")} · `}
                  {a.course_code} ·{" "}
                  <span className={dueClass(a.due_at)}>
                    {a.due_at ? t("detail.due", { due: localTime(a.due_at) }) : t("detail.noDue")}
                  </span>
                  {a.blocking_todos > 0 && <span className="attention"> · {t("assignments.needsYou", { n: a.blocking_todos })}</span>}
                </span>
              </div>
              <span className="row-end">
                <StateBadge state={a.state} />
              </span>
            </a>
          ))}
        </div>
      )}
    </div>
  );
}

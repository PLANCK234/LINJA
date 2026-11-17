import { api } from "../api";
import { StateBadge } from "../components/Status";
import { localTime, t } from "../i18n";
import { useData } from "../useData";
import { Feedback } from "./Feedback";
import { dueClass } from "./Today";

export function AssignmentsPage() {
  const { data, error, authError } = useData(api.assignments, []);
  if (!data) return <Feedback error={error} authError={authError} />;
  return (
    <div>
      <h1>{t("assignments.title")}</h1>
      {data.length === 0 ? (
        <p className="muted section">{t("assignments.empty")}</p>
      ) : (
        <div className="group section">
          {data.map((a) => (
            <a key={a.id} className="row" href={`#/assignments/${a.id}`}>
              <div className="row-main">
                <span>{a.title}</span>
                <span className="row-meta">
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

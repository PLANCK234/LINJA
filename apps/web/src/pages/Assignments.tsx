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
        <ul className="list section">
          {data.map((a) => (
            <li key={a.id} className="card">
              <div className="card-row">
                <a href={`#/assignments/${a.id}`}>
                  {a.course_code} {a.title}
                </a>
                <StateBadge state={a.state} />
              </div>
              <div className="card-row small">
                <span className={dueClass(a.due_at)}>
                  {a.due_at ? t("detail.due", { due: localTime(a.due_at) }) : t("detail.noDue")}
                </span>
                {a.blocking_todos > 0 && <span className="attention">{t("assignments.needsYou", { n: a.blocking_todos })}</span>}
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

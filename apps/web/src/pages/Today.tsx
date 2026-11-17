import { api } from "../api";
import { StateBadge } from "../components/Status";
import { TodoItem } from "../components/TodoItem";
import { localTime, t } from "../i18n";
import { useData } from "../useData";
import { Feedback } from "./Feedback";

/** "Today": what needs me, what is due soon, what did the AI finish (DESIGN.md §5).
 * No charts, no usage stats. */
export function TodayPage() {
  const { data, error, authError, reload } = useData(api.today, []);
  if (!data) return <Feedback error={error} authError={authError} />;

  const nextDue = data.due_soon[0];
  const summary =
    data.needs_you.length === 0
      ? t("today.summary.calm")
      : t("today.summary.todos", { n: data.needs_you.length }) +
        (nextDue ? t("today.summary.nextDue", { due: localTime(nextDue.due_at) }) : "");

  const done = (id: number) => void api.todoDone(id).then(reload);

  return (
    <div>
      <h1>{t("today.title")}</h1>
      <p className="summary">{summary}</p>

      <section className="section" aria-labelledby="needs-you">
        <h2 id="needs-you">{t("today.needsYou")}</h2>
        {data.needs_you.length === 0 ? (
          <p className="muted">{t("today.empty.needsYou")}</p>
        ) : (
          <ul className="group">
            {data.needs_you.map((todo) => (
              <TodoItem key={todo.id} todo={todo} onDone={done} />
            ))}
          </ul>
        )}
      </section>

      <section className="section" aria-labelledby="due-soon">
        <h2 id="due-soon">{t("today.dueSoon")}</h2>
        {data.due_soon.length === 0 ? (
          <p className="muted">{t("today.empty.dueSoon")}</p>
        ) : (
          <div className="group">
            {data.due_soon.map((a) => (
              <a key={a.id} className="row" href={`#/assignments/${a.id}`}>
                <div className="row-main">
                  <span>{a.title}</span>
                  <span className="row-meta">
                    {a.course_code} · <span className={dueClass(a.due_at)}>{t("detail.due", { due: localTime(a.due_at) })}</span>
                  </span>
                </div>
                <span className="row-end">
                  <StateBadge state={a.state} />
                </span>
              </a>
            ))}
          </div>
        )}
      </section>

      <section className="section" aria-labelledby="finished">
        <h2 id="finished">{t("today.finished")}</h2>
        {data.recently_finished.length === 0 ? (
          <p className="muted">{t("today.empty.finished")}</p>
        ) : (
          <div className="group">
            {data.recently_finished.map((r) => (
              <a key={r.run_id} className="row" href={`#/assignments/${r.assignment_id}`}>
                <div className="row-main">
                  <span>{r.title}</span>
                  <span className="row-meta">{r.course_code}</span>
                </div>
                <span className="row-end row-meta">{localTime(r.finished_at)}</span>
              </a>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}

/** Amber within 24 h, brick red within 3 h (DESIGN.md §2). */
export function dueClass(iso: string | null): string {
  if (!iso) return "muted";
  const hours = (new Date(iso).getTime() - Date.now()) / 3_600_000;
  if (hours <= 3) return "urgent";
  if (hours <= 24) return "attention";
  return "muted";
}

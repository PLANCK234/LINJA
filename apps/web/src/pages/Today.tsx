import { api } from "../api";
import { FirstSync } from "../components/FirstSync";
import { GettingStarted } from "../components/GettingStarted";
import { StateBadge } from "../components/Status";
import { GlobalStage } from "../components/AgentStage";
import { TodoItem } from "../components/TodoItem";
import { UpdateBanner } from "../components/Update";
import { localTime, t } from "../i18n";
import { useData } from "../useData";
import { useFlip } from "../useFlip";
import { Feedback } from "./Feedback";
import { UsageBanner } from "./Usage";
import { CompanionCard } from "./Companion";
import { TodayLessons } from "../components/SelfCourse";

/** "Today": what needs me, what is due soon, what did the AI finish (DESIGN.md §5).
 * No charts, no usage stats. */
export function TodayPage() {
  const { data, error, authError, reload } = useData(api.today, []);
  const settings = useData(api.settings, []);
  // Rows slide when one is done or a new one arrives (DESIGN §7 丝滑).
  const todoList = useFlip<HTMLUListElement>(data?.needs_you.map((x) => x.id).join());
  const dueList = useFlip<HTMLDivElement>(data?.due_soon.map((x) => `${x.id}:${x.state}`).join());
  if (!data) return <Feedback error={error} authError={authError} />;

  const nextDue = data.due_soon[0];
  const summary =
    data.needs_you.length === 0
      ? t("today.summary.calm")
      : t("today.summary.todos", { n: data.needs_you.length }) +
        (nextDue ? t("today.summary.nextDue", { due: localTime(nextDue.due_at) }) : "");

  const done = (id: number) => void api.todoDone(id).then(reload);
  // Assignments are for Canvas or added by hand: without either there is nothing to show
  // about them (REQUIREMENTS §4.15, DESIGN 自学课程与跳过).
  const assignments = Boolean(settings.data?.canvas.logged_in) || data.due_soon.length > 0 || data.recently_finished.length > 0;

  return (
    <div>
      <h1>{t("today.title")}</h1>
      <p className="summary">{summary}</p>
      <UsageBanner />
      <GettingStarted />
      <FirstSync />
      <UpdateBanner />
      <GlobalStage />
      <TodayLessons />

      <section className="section" aria-labelledby="needs-you">
        <h2 id="needs-you">{t("today.needsYou")}</h2>
        {data.needs_you.length === 0 ? (
          <p className="muted">{t("today.empty.needsYou")}</p>
        ) : (
          <ul className="group flip-list" ref={todoList}>
            {data.needs_you.map((todo) => (
              <TodoItem key={todo.id} todo={todo} onDone={done} />
            ))}
          </ul>
        )}
      </section>

      <PracticeHero />
      <CompanionCard />

      {assignments && (
      <section className="section" aria-labelledby="due-soon">
        <h2 id="due-soon">{t("today.dueSoon")}</h2>
        {data.due_soon.length === 0 ? (
          <p className="muted">{t("today.empty.dueSoon")}</p>
        ) : (
          <div className="group flip-list" ref={dueList}>
            {data.due_soon.map((a) => (
              <a key={a.id} data-flip={a.id} className="row" href={`#/assignments/${a.id}`}>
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
      )}

      {assignments && (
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
      )}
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

/** Today's drill (DESIGN 今日的练习区): hidden when there is nothing to practise. */
function PracticeHero() {
  const { data } = useData(api.practiceSummary, []);
  // The nearest exam within two weeks (REQUIREMENTS §4.10 考前复习).
  const exam = data?.exams[0];
  if (!data || (data.today === 0 && !exam)) return null;
  const days = exam ? Math.max(0, Math.ceil((new Date(exam.at).getTime() - Date.now()) / 86_400_000)) : 0;
  const start = () =>
    void api.startPractice({ kind: "daily" }).then((p) => {
      window.location.hash = `#/practice/${p.id}`;
    });
  return (
    <section className="section" aria-labelledby="practice-today">
      <div className="hero">
        <div className="stack stack-tight">
          <span id="practice-today" className="hero-muted">
            {t("today.practice")}
          </span>
          {data.today > 0 && <span className="hero-number">{t("today.practiceCount", { n: data.today })}</span>}
          {data.reviews > 0 && <span className="hero-muted">{t("today.practiceReviews", { n: data.reviews })}</span>}
          {exam && <span className="hero-muted">{t("today.exam", { title: exam.title, days })}</span>}
        </div>
        <div className="card-row">
          {exam && (
            <a className="button button-large" href={`#/courses/${exam.course_id}`}>
              {t("today.examReview")}
            </a>
          )}
          {data.today > 0 && (
            <button className="button button-large" type="button" onClick={start}>
              {t("today.practiceStart")}
            </button>
          )}
        </div>
      </div>
    </section>
  );
}

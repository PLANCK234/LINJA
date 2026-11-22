import { Rich, RichInline } from "../components/Rich";
import { useState } from "react";
import { api, type AssignmentDetail, type Documents, type Fallback } from "../api";
import { AssignmentBrief } from "../components/AssignmentBrief";
import { AssignmentStage } from "../components/AgentStage";
import { FlowStrip } from "../components/FlowStrip";
import { SolverChat } from "../components/SolverChat";
import { OriginTag, StateBadge, SubmissionBadge } from "../components/Status";
import { TodoItem } from "../components/TodoItem";
import { localTime, t } from "../i18n";
import { useData } from "../useData";
import { Feedback } from "./Feedback";
import { dueClass } from "./Today";

// Fixed order, TODO first (DESIGN.md §5).
const TABS = ["todo", "chat", "task", "answers", "review", "learn", "submit"] as const;
type Tab = (typeof TABS)[number];

export function AssignmentDetailPage({ id }: { id: number }) {
  const detail = useData(() => api.assignment(id), [id]);
  const docs = useData(() => api.documents(id), [id]);
  const [tab, setTab] = useState<Tab>("todo");
  // All hooks before the early return: React needs the same hooks on every render.
  const [problem, setProblem] = useState<string | null>(null);
  const a = detail.data;
  if (!a) return <Feedback error={detail.error} authError={detail.authError} />;

  const fail = (e: unknown) => setProblem(t("error.generic", { detail: e instanceof Error ? e.message : String(e) }));
  const start = () => void api.start(id, false).then(detail.reload).catch(fail);
  // With an AI version, carrying on from it is the normal next step (REQUIREMENTS §4.12).
  const carryOn = () => void api.revise(id).then(detail.reload).catch(fail);
  const redo = () => {
    if (window.confirm(t("detail.redoConfirm"))) void api.start(id, true).then(detail.reload).catch(fail);
  };
  const hasAi = a.versions.some((v) => v.origin === "ai");

  return (
    <div>
      <p className="small">
        <a href="#/assignments">{t("detail.back")}</a>
      </p>
      <div className="card-row">
        <h1>{a.title}</h1>
        {a.can_start && (
          <div className="card-row">
            {hasAi ? (
              <>
                <button className="button" type="button" onClick={redo}>
                  {t("detail.redo")}
                </button>
                <button className="button button-primary" type="button" onClick={carryOn}>
                  {t("detail.carryOn")}
                </button>
              </>
            ) : (
              <button className="button button-primary" type="button" onClick={start}>
                {t("detail.start")}
              </button>
            )}
          </div>
        )}
      </div>
      {problem && <p role="status">{problem}</p>}
      <p className="muted">{a.course_name}</p>
      <AssignmentStage id={a.id} />
      <FlowStrip id={a.id} />
      {!a.active && <p className="muted">{t("detail.inactive")}</p>}
      <div className="card-row">
        <span className={dueClass(a.due_at)}>{a.due_at ? t("detail.due", { due: localTime(a.due_at) }) : t("detail.noDue")}</span>
        <StateBadge state={a.state} />
        <SubmissionBadge status={a.submission?.status ?? null} />
      </div>

      <div className="tabs" role="tablist">
        {TABS.map((name) => (
          <button
            key={name}
            className="tab"
            role="tab"
            type="button"
            aria-selected={tab === name}
            onClick={() => setTab(name)}
          >
            {t(`tab.${name}`)}
          </button>
        ))}
      </div>

      <div className="tab-panel" role="tabpanel">
        {tab === "todo" && <TodoTab a={a} reload={detail.reload} />}
        {tab === "chat" && <SolverChat id={a.id} canRevise={a.versions.some((v) => v.origin === "ai") && a.can_start} />}
        {tab === "task" && <AssignmentBrief id={a.id} />}
        {tab === "answers" && <AnswersTab a={a} reload={detail.reload} />}
        {tab === "review" && <ReviewTab a={a} />}
        {tab === "learn" && <LearnTab docs={docs.data} />}
        {tab === "submit" && <SubmitTab a={a} reload={detail.reload} />}
      </div>
    </div>
  );
}

function TodoTab({ a, reload }: { a: AssignmentDetail; reload: () => void }) {
  if (a.todos.length === 0) return <p className="muted">{t("today.empty.needsYou")}</p>;
  return (
    <ul className="group">
      {a.todos.map((todo) => (
        <TodoItem key={todo.id} todo={todo} showAssignment={false} onDone={(tid) => void api.todoDone(tid).then(reload)} />
      ))}
    </ul>
  );
}

function AnswersTab({ a, reload }: { a: AssignmentDetail; reload: () => void }) {
  const [note, setNote] = useState<string | null>(null);
  const run = (p: Promise<unknown>, ok?: string) =>
    void p
      .then(() => {
        setNote(ok ?? null);
        reload();
      })
      .catch((e: unknown) => setNote(t("error.generic", { detail: e instanceof Error ? e.message : String(e) })));
  return (
    <div className="stack">
      <MinePanel aid={a.id} onAction={run} />
      {note && <p role="status">{note}</p>}
      {a.versions.length === 0 ? (
        <p className="muted">{t("detail.noVersions")}</p>
      ) : (
    <ul className="list">
      {[...a.versions].reverse().map((v) => (
        <li key={v.id} className="card">
          <div className="card-row">
            <span>
              <OriginTag origin={v.origin} /> {t("detail.version", { n: v.version })}
            </span>
            {v.is_candidate ? (
              <span className="status status-done">
                <span aria-hidden="true">✓</span>
                {t("detail.isCandidate")}
              </span>
            ) : (
              <button className="button" type="button" onClick={() => void api.setCandidate(a.id, v.id).then(reload)}>
                {t("detail.setCandidate")}
              </button>
            )}
          </div>
          <span className="muted mono small">{v.path}</span>
          <div className="card-row">
            {v.origin === "ai" && (
              <button className="button" type="button" onClick={() => run(api.mineSeed(a.id, v.id))}>
                {t("mine.seed")}
              </button>
            )}
            <button className="button" type="button" onClick={() => run(api.requestReview(v.id), t("mine.reviewQueued"))}>
              {t("mine.requestReview")}
            </button>
          </div>
        </li>
      ))}
    </ul>
      )}
    </div>
  );
}

/** The student's working folder: LINJA only watches it and saves copies on request. */
function MinePanel({ aid, onAction }: { aid: number; onAction: (p: Promise<unknown>) => void }) {
  const mine = useData(() => api.mine(aid), [aid]);
  const m = mine.data;
  if (!m) return null;
  return (
    <div className="card">
      <h2>{t("mine.title")}</h2>
      <span className="muted small">
        {t("mine.where", { path: "" })}
        <span className="mono">{m.draft_path}</span>
      </span>
      {m.seeded_from && <span className="muted small">{t("mine.seededFrom", { n: m.seeded_from.version })}</span>}
      <div className="card-row">
        <span className={m.unsaved_changes ? "attention" : "muted"}>
          {m.files === 0 ? t("mine.empty") : m.unsaved_changes ? t("mine.unsaved") : t("mine.clean")}
        </span>
        <button
          className="button"
          type="button"
          disabled={!m.unsaved_changes}
          onClick={() => onAction(api.mineSnapshot(aid).then(mine.reload))}
        >
          {t("mine.snapshot")}
        </button>
      </div>
    </div>
  );
}

function ReviewTab({ a }: { a: AssignmentDetail }) {
  if (a.reviews.length === 0) return <p className="muted">{t("detail.noReview")}</p>;
  return (
    <ul className="list">
      {[...a.reviews].reverse().map((r) => (
        <li key={r.id} className="card">
          <div className="card-row">
            <h2>{t("detail.round", { n: r.round })}</h2>
            {r.estimated_score && <span className="muted">{t("detail.score", { score: r.estimated_score })}</span>}
          </div>
          <Rich text={r.summary} />
          <ul className="list">
            {r.issues.map((i, n) => (
              <li key={n}>
                <span className={i.severity === "major" ? "attention" : "muted"}>[{i.criterion}]</span>{" "}
                <RichInline text={i.problem} />
                <div className="muted small">
                  <RichInline text={i.suggestion} />
                </div>
              </li>
            ))}
          </ul>
        </li>
      ))}
    </ul>
  );
}

function LearnTab({ docs }: { docs: Documents | null }) {
  if (!docs) return <p className="loading">{t("loading")}</p>;
  if (docs.study.length === 0) return <p className="muted">{t("detail.noStudy")}</p>;
  const latest = docs.study[docs.study.length - 1]!;
  return <Rich className="doc" text={latest.text} />;
}

function SubmitTab({ a, reload }: { a: AssignmentDetail; reload: () => void }) {
  const [result, setResult] = useState<string | null>(null);
  const [mode, setMode] = useState<Fallback["mode"]>(a.fallback.mode);
  const [minutes, setMinutes] = useState<number>(a.fallback.minutes || 60);
  const hasCandidate = a.versions.some((v) => v.is_candidate);

  const submit = () =>
    void api.submit(a.id).then((r) => {
      setResult(t(`detail.submitResult.${r.outcome}`, { reason: r.reason }));
      reload();
    });
  const save = () => void api.setFallback(a.id, mode, mode === "before_deadline" ? minutes : 0).then(reload);

  return (
    <div className="stack">
      <div className="card">
        {hasCandidate ? (
          <button className="button button-primary" type="button" onClick={submit}>
            {t("detail.submitNow")}
          </button>
        ) : (
          <p className="muted">{t("detail.submitNeedsCandidate")}</p>
        )}
        {result && <p role="status">{result}</p>}
      </div>

      <fieldset className="card">
        <legend>{t("fallback.title")}</legend>
        {(["off", "on_done", "before_deadline"] as const).map((m) => (
          <label key={m}>
            <input type="radio" name="fallback" checked={mode === m} onChange={() => setMode(m)} /> {t(`fallback.${m}`)}
          </label>
        ))}
        {mode === "before_deadline" && (
          <label>
            {t("fallback.minutes")}{" "}
            <input type="number" min={1} value={minutes} onChange={(e) => setMinutes(Number(e.target.value))} />
          </label>
        )}
        {mode !== "off" && (
          // Plain sentences, not hidden and not alarming (DESIGN.md §5 "兜底设置的呈现").
          <div className="stack stack-tight">
            <p>{t(`fallback.explain.when.${mode}`, { minutes })}</p>
            <p>{t("fallback.explain.what")}</p>
            <p>{attemptsText(a.allowed_attempts)}</p>
            <p className="muted">{t("fallback.explain.awake")}</p>
          </div>
        )}
        <div>
          <button className="button" type="button" onClick={save}>
            {t("fallback.save")}
          </button>
        </div>
      </fieldset>
    </div>
  );
}

function attemptsText(attempts: number | null): string {
  if (attempts === null || attempts === -1) return t("fallback.explain.attempts.unlimited");
  if (attempts === 1) return t("fallback.explain.attempts.one");
  return t("fallback.explain.attempts.n", { n: attempts });
}

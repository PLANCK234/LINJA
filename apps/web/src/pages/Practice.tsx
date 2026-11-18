import { Rich } from "../components/Rich";
import { useEffect, useState } from "react";
import { api, type Practice, type Question } from "../api";
import { t } from "../i18n";
import { useData } from "../useData";
import { Feedback } from "./Feedback";

/** One question at a time, full focus (DESIGN 练习). Number keys pick options, Enter
 * submits, arrow keys move between questions. */
export function PracticePage({ id }: { id: number }) {
  const { data, error, authError, reload } = useData(() => api.practice(id), [id]);
  const [index, setIndex] = useState(0);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  const questions = data?.questions ?? [];
  const q: Question | undefined = questions[index];
  const finished = Boolean(data?.finished_at);

  useEffect(() => {
    setDraft(q?.attempt?.answer ?? "");
  }, [q?.id]);

  const submit = (answer: string) => {
    if (!q || q.attempt || busy || !answer.trim()) return;
    setBusy(true);
    api
      .answer(id, q.id, answer)
      .then(() => reload())
      .catch((e: unknown) => setProblem(e instanceof Error ? e.message : String(e)))
      .finally(() => setBusy(false));
  };
  const handIn = () => void api.finishPractice(id).then(reload);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!q || (e.target as HTMLElement).tagName === "TEXTAREA") return;
      if (e.key === "ArrowRight") setIndex((i) => Math.min(i + 1, questions.length - 1));
      else if (e.key === "ArrowLeft") setIndex((i) => Math.max(i - 1, 0));
      else if (q.kind === "choice" && /^[1-9]$/.test(e.key)) setDraft(q.options[Number(e.key) - 1] ?? draft);
      else if (e.key === "Enter") submit(draft);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  if (!data) return <Feedback error={error} authError={authError} />;
  const answered = questions.filter((x) => x.attempt).length;

  if (finished) return <Result p={data} />;
  if (!q) return <p className="muted">{t("practice.empty")}</p>;

  return (
    <div className="practice">
      <p className="small">
        <a href={data.course_id ? `#/courses/${data.course_id}` : "#/"}>{t("practice.leave")}</a>
      </p>
      <div className="stack stack-tight">
        <div className="card-row">
          <span className="muted">
            {t(`practice.kind.${data.kind}`)} · {t("practice.position", { n: index + 1, total: questions.length })}
          </span>
          {data.time_limit_min > 0 && <Timer start={data.started_at} minutes={data.time_limit_min} />}
        </div>
        <div className="progress" aria-hidden="true">
          <span style={{ width: `${(answered / questions.length) * 100}%` }} />
        </div>
      </div>

      <span className="muted small">{q.point}</span>
      <Rich className="question-stem" text={q.stem} />
      <Answer q={q} draft={draft} setDraft={setDraft} />

      {q.attempt && <Outcome q={q} />}
      {problem && <p role="status">{t("error.generic", { detail: problem })}</p>}

      <div className="practice-nav">
        <button className="button" type="button" disabled={index === 0} onClick={() => setIndex(index - 1)}>
          {t("practice.prev")}
        </button>
        <span className="card-row">
          {!q.attempt && (
            <button className="button button-primary" type="button" disabled={busy || !draft.trim()} onClick={() => submit(draft)}>
              {busy ? t("practice.grading") : t("practice.submit")}
            </button>
          )}
          {index < questions.length - 1 ? (
            <button className="button" type="button" onClick={() => setIndex(index + 1)}>
              {t("practice.next")}
            </button>
          ) : (
            <button className="button button-primary" type="button" onClick={handIn}>
              {t("practice.handIn")}
            </button>
          )}
        </span>
      </div>
    </div>
  );
}

function Answer({ q, draft, setDraft }: { q: Question; draft: string; setDraft: (s: string) => void }) {
  const locked = Boolean(q.attempt);
  if (q.kind === "choice" || q.kind === "true_false") {
    const options = q.kind === "choice" ? q.options : ["true", "false"];
    return (
      <ul className="options">
        {options.map((o, i) => {
          const chosen = (q.attempt?.answer ?? draft) === o;
          const right = q.answer !== undefined && o === q.answer;
          const cls = q.attempt && q.answer !== undefined ? (right ? "is-right" : chosen ? "is-wrong" : "") : "";
          return (
            <li key={o}>
              <button className={`option ${cls}`} type="button" aria-pressed={chosen} disabled={locked} onClick={() => setDraft(o)}>
                <span className="option-key">{q.kind === "choice" ? i + 1 : ""}</span>
                <span>{q.kind === "true_false" ? t(`practice.tf.${o}`) : o}</span>
                {chosen && <span aria-hidden="true">✓</span>}
              </button>
            </li>
          );
        })}
      </ul>
    );
  }
  return (
    <textarea
      className="answer-box"
      aria-label={t("practice.yourAnswer")}
      placeholder={t(q.kind === "fill" ? "practice.fillHint" : "practice.writeHint")}
      value={draft}
      disabled={locked}
      onChange={(e) => setDraft(e.target.value)}
    />
  );
}

function Outcome({ q }: { q: Question }) {
  const a = q.attempt;
  if (!a) return null;
  if (a.correct === null && q.answer === undefined) return <p className="muted">{t("practice.savedForLater")}</p>;
  const cls = a.correct === null ? "" : a.correct ? "is-right" : "is-wrong";
  return (
    <div className={`feedback ${cls}`}>
      <strong>
        {a.correct === null ? t("practice.ungraded") : a.correct ? t("practice.right") : t("practice.wrong")}
        {a.graded_by === "coach" && a.score !== null ? ` · ${Math.round(a.score * 100)}` : ""}
      </strong>
      {a.feedback && <Rich text={a.feedback} />}
      {q.answer !== undefined && <p>{t("practice.modelAnswer", { answer: q.answer })}</p>}
      {q.explanation && <Rich className="muted" text={q.explanation} />}
    </div>
  );
}

function Timer({ start, minutes }: { start: string; minutes: number }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  const left = Math.max(0, new Date(start).getTime() + minutes * 60_000 - now);
  const mm = Math.floor(left / 60_000);
  const ss = Math.floor((left % 60_000) / 1000);
  return (
    <span className={left < 5 * 60_000 ? "urgent mono" : "mono"} role="timer">
      {String(mm).padStart(2, "0")}:{String(ss).padStart(2, "0")}
    </span>
  );
}

function Result({ p }: { p: Practice }) {
  const wrong = p.questions.filter((q) => q.attempt?.correct === false);
  return (
    <div className="practice">
      <p className="small">
        <a href={p.course_id ? `#/courses/${p.course_id}` : "#/"}>{t("practice.leave")}</a>
      </p>
      <span className="muted">{t(`practice.kind.${p.kind}`)}</span>
      <span className="score">{Math.round(p.score ?? 0)}</span>
      <p className="summary">
        {wrong.length === 0 ? t("practice.result.clean") : t("practice.result.mistakes", { n: wrong.length })}
      </p>
      <ul className="list">
        {p.questions.map((q) => (
          <li key={q.id} className="card">
            <span className="muted small">{q.point}</span>
            <Rich text={q.stem} />
            <Outcome q={q} />
            {!q.attempt && <span className="muted">{t("practice.skipped")}</span>}
          </li>
        ))}
      </ul>
    </div>
  );
}

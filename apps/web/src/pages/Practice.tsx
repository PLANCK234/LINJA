import { SkipPoint } from "../components/SelfCourse";
import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from "react";
import { api, type AnswerInput, type Practice, type Question } from "../api";
import { AgentFace } from "../components/AgentFace";
import { SaveMistake } from "../components/MistakeCard";
import { asMath, Rich } from "../components/Rich";
import { questionShown } from "../question";
import { t } from "../i18n";
import { useData } from "../useData";
import { Feedback } from "./Feedback";

/* Typing first, one page (DESIGN 练习, owner 2026-11-19): every question can be done
 * with the keyboard alone; "hand it to the Coach" checks everything at once, in the
 * background, and results appear as they come. Drafts live apart from the loaded
 * practice, because the page reloads on every server event. */

const BLANK = /_{3,}|＿{2,}/;
const TF_KEYS: Record<string, string> = { t: "true", "1": "true", "对": "true", f: "false", "2": "false", "错": "false" };

type Drafts = Record<number, string>;

function draftKey(id: number): string {
  return `linja.practice.${id}`;
}

function loadDrafts(id: number): Drafts {
  try {
    return JSON.parse(window.localStorage.getItem(draftKey(id)) ?? "{}") as Drafts;
  } catch {
    return {};
  }
}

function saveDrafts(id: number, drafts: Drafts): void {
  try {
    window.localStorage.setItem(draftKey(id), JSON.stringify(drafts));
  } catch {
    // Private windows may refuse storage; drafts then live only in this page.
  }
}

export function PracticePage({ id, onLeave, leaveLabel }: { id: number; onLeave?: () => void; leaveLabel?: string }) {
  const { data, error, authError, reload } = useData(() => api.practice(id), [id]);
  const [drafts, setDrafts] = useState<Drafts>(() => loadDrafts(id));
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const seconds = useRef<Record<number, number>>({});
  const focusedAt = useRef<{ qid: number; at: number } | null>(null);
  const cards = useRef<Record<number, HTMLElement | null>>({});

  const questions = data?.questions ?? [];
  const finished = Boolean(data?.finished_at);
  const mock = data?.kind === "mock";

  useEffect(() => {
    saveDrafts(id, drafts);
  }, [id, drafts]);

  const setDraft = useCallback((qid: number, text: string) => setDrafts((d) => ({ ...d, [qid]: text })), []);

  // Time on each question, as a hint for the Coach (lazy typing vs not knowing).
  const enter = (qid: number) => {
    leave();
    focusedAt.current = { qid, at: Date.now() };
  };
  const leave = () => {
    const f = focusedAt.current;
    if (f) seconds.current[f.qid] = (seconds.current[f.qid] ?? 0) + (Date.now() - f.at) / 1000;
    focusedAt.current = null;
  };
  const spent = (qid: number): number | undefined => {
    const f = focusedAt.current;
    const live = f && f.qid === qid ? (Date.now() - f.at) / 1000 : 0;
    const total = (seconds.current[qid] ?? 0) + live;
    return total > 0 ? Math.round(total) : undefined;
  };

  const draftOf = (q: Question): string => drafts[q.id] ?? (q.kind === "code" ? q.code?.starter ?? "" : "");
  const open = questions.filter((q) => !q.attempt);
  const typed: AnswerInput[] = open
    .filter((q) => draftOf(q).trim() && !(q.kind === "code" && draftOf(q).trim() === (q.code?.starter ?? "").trim()))
    .map((q) => ({ question_id: q.id, answer: draftOf(q), seconds: spent(q.id) }));
  const failed = questions.some((q) => q.attempt?.check_failed);

  const fail = (e: unknown) => setProblem(e instanceof Error ? e.message : String(e));
  const move = (from: number, step: number) => {
    const next = questions[Math.max(0, Math.min(questions.length - 1, from + step))];
    const el = next ? cards.current[next.id] : null;
    if (el) {
      el.scrollIntoView({ block: "center", behavior: "smooth" });
      el.querySelector<HTMLElement>("input, textarea, button.option")?.focus();
    }
  };
  const checkOne = (q: Question, index: number) => {
    const text = draftOf(q);
    if (mock || q.attempt || busy || !text.trim()) return;
    setBusy(true);
    api
      .answer(id, { question_id: q.id, answer: text, seconds: spent(q.id) })
      .then(() => {
        reload();
        move(index, 1);
      })
      .catch(fail)
      .finally(() => setBusy(false));
  };
  const checkAll = () => {
    if (busy || (typed.length === 0 && !failed)) return Promise.resolve();
    setBusy(true);
    return api
      .checkPractice(id, typed)
      .then(() => reload())
      .catch(fail)
      .finally(() => setBusy(false));
  };
  const handIn = () => {
    void checkAll()
      .then(() => api.finishPractice(id))
      .then(() => {
        reload();
        window.scrollTo({ top: 0, behavior: "smooth" });
      })
      .catch(fail);
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.ctrlKey && e.shiftKey && e.key === "Enter") {
        e.preventDefault();
        if (!mock) void checkAll();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const peek = (q: Question) => void api.peek(id, q.id).then(reload).catch(fail);
  const judge = (q: Question, knew: boolean, index: number) =>
    void api
      .judge(id, q.id, knew)
      .then(() => {
        reload();
        move(index, 1);
      })
      .catch(fail);
  // While the Coach writes an explanation, look again now and then.
  const writing = questions.some((q) => q.explained?.status === "pending");
  useEffect(() => {
    if (!writing) return undefined;
    const timer = window.setInterval(reload, 3000);
    return () => window.clearInterval(timer);
  }, [writing, reload]);

  const counts = useMemo(() => {
    const answered = questions.filter((q) => q.attempt).length;
    const checked = questions.filter((q) => q.attempt && !q.attempt.checking && q.attempt.correct !== null).length;
    return { answered, checked };
  }, [questions]);

  if (!data) return <Feedback error={error} authError={authError} />;
  if (questions.length === 0) return <p className="muted">{t("practice.empty")}</p>;

  return (
    <div className="practice practice-sheet">
      <div className="practice-top">
        <div className="card-row">
          {onLeave ? (
            <button className="link-button small" type="button" onClick={onLeave}>
              {leaveLabel ?? t("ws.backToMaterial")}
            </button>
          ) : (
            <a className="small" href={data.course_id ? `#/courses` : "#/"}>
              {t("practice.leave")}
            </a>
          )}
          <span className="muted small">
            {data.title ? `${data.title} · ` : ""}
            {t(`practice.kind.${data.kind}`)} · {t("practice.counts", { answered: counts.answered, checked: counts.checked, total: questions.length })}
          </span>
          {data.time_limit_min > 0 && !finished && <Timer start={data.started_at} minutes={data.time_limit_min} />}
        </div>
        <div className="progress progress-double" aria-hidden="true">
          <span style={{ width: `${(counts.answered / questions.length) * 100}%` }} />
          <span style={{ width: `${(counts.checked / questions.length) * 100}%` }} />
        </div>
      </div>

      {finished && <Summary p={data} />}

      <ol className="sheet">
        {questions.map((q, i) => {
          const shown = questionShown(q);
          return (
          <li
            key={q.id}
            ref={(el) => {
              cards.current[q.id] = el;
            }}
            className={`card sheet-card${q.skipped ? " is-skipped" : ""}`}
            onFocus={() => enter(q.id)}
            onBlur={leave}
          >
            <div className="card-row">
              <span className="sheet-head">
                <span className="sheet-no mono">{i + 1}</span>
                <span className="tag">{t(`practice.type.${q.kind}`)}</span>
              </span>
              <span className="card-row">
                <span className="muted small">
                  {shown.point}
                  {q.origin === "external" ? ` · ${t("practice.external")}` : ""}
                </span>
                {q.point_id && !finished && !q.attempt && <SkipPoint pointId={q.point_id} skipped={Boolean(q.skipped)} onChanged={reload} />}
              </span>
            </div>
            {q.kind === "fill" && !q.attempt && !finished ? (
              <FillStem q={q} value={draftOf(q)} onChange={(v) => setDraft(q.id, v)} onEnter={() => checkOne(q, i)} />
            ) : (
              <Rich className="question-stem" text={shown.stem} />
            )}
            {q.code?.example && <Rich className="code-example" text={"```" + q.code.language + "\n" + q.code.example + "\n```"} />}
            {!(q.kind === "fill" && !q.attempt && !finished) && (
              <AnswerArea
                q={q}
                value={q.attempt ? q.attempt.answer : draftOf(q)}
                locked={Boolean(q.attempt) || finished}
                onChange={(v) => setDraft(q.id, v)}
                onEnter={() => checkOne(q, i)}
                onMove={(step) => move(i, step)}
              />
            )}
            {!q.attempt && !finished && !mock && !q.peeked && (
              <div className="card-row">
                <span className="muted small">{t(q.kind === "code" || q.kind === "short_answer" || q.kind === "calculation" ? "practice.keysLong" : "practice.keysShort")}</span>
                <span className="card-row">
                  {/* Knowing it and not wanting to type it (owner, 2026-11-28): the answer at once. */}
                  <button className="button" type="button" onClick={() => peek(q)} title={t("practice.peekHint")}>
                    {t("practice.peek")}
                  </button>
                  <button className="button" type="button" disabled={busy || !draftOf(q).trim()} onClick={() => checkOne(q, i)}>
                    {t("practice.checkOne")}
                  </button>
                </span>
              </div>
            )}
            {!q.attempt && q.peeked && !finished && (
              <div className="feedback is-peeked">
                <ModelAnswer q={q} />
                <div className="card-row">
                  <span className="muted small">{t("practice.judgeAsk")}</span>
                  <span className="card-row">
                    <button className="button" type="button" onClick={() => judge(q, false, i)}>
                      {t("practice.notYet")}
                    </button>
                    <button className="button button-primary" type="button" onClick={() => judge(q, true, i)}>
                      {t("practice.knewIt")}
                    </button>
                  </span>
                </div>
              </div>
            )}
            {q.attempt && <Outcome q={q} mock={mock && !finished} />}
            {q.answer !== undefined && <Explain pid={id} q={q} onAsked={reload} />}
            {(!mock || finished) && <SaveMistake pid={id} q={q} onSaved={reload} />}
          </li>
          );
        })}
      </ol>

      {problem && <p role="status">{t("error.generic", { detail: problem })}</p>}

      {!finished && (
        <div className="practice-bar">
          <span className="muted small">{data.checking > 0 ? t("practice.coachChecking", { n: data.checking }) : t("practice.allKeys")}</span>
          <span className="card-row">
            {!mock && (
              <button className="button button-primary" type="button" disabled={busy || (typed.length === 0 && !failed)} onClick={() => void checkAll()}>
                {typed.length === 0 && failed ? t("practice.retryCheck") : t("practice.checkAll", { n: typed.length })}
              </button>
            )}
            <button className={`button ${mock ? "button-primary" : ""}`} type="button" disabled={busy} onClick={handIn}>
              {t("practice.handIn")}
            </button>
          </span>
        </div>
      )}
    </div>
  );
}

type StemPiece = { text: string; blank: number | null };

/** Splits a fill-in stem into text and blanks, in reading order. A blank written inside a
 * formula cannot hold an input (owner, 2026-11-23: those formulas did not render): it shows
 * as a numbered box in the formula, and its input goes under the question. */
export function fillPieces(stem: string): { pieces: StemPiece[]; inMath: number[]; count: number } {
  const pieces: StemPiece[] = [];
  const inMath: number[] = [];
  let count = 0;
  for (const part of stem.split(/(\$\$[\s\S]+?\$\$|\$[^$\n]+?\$)/)) {
    if (!part) continue;
    if (part.startsWith("$")) {
      const tex = part.replace(/\\text\{\s*([_＿]{2,})\s*\}/g, "$1").replace(new RegExp(BLANK.source, "g"), () => {
        inMath.push(count);
        count += 1;
        return `\\boxed{\\,${count}\\,}`;
      });
      pieces.push({ text: tex, blank: null });
      continue;
    }
    const bits = part.split(BLANK);
    bits.forEach((bit, i) => {
      if (bit) pieces.push({ text: bit, blank: null });
      if (i < bits.length - 1) {
        pieces.push({ text: "", blank: count });
        count += 1;
      }
    });
  }
  return { pieces, inMath, count: Math.max(1, count) };
}

/** The blanks of a fill-in question are inputs inside the sentence. */
export function FillStem({ q, value, onChange, onEnter }: { q: Question; value: string; onChange: (v: string) => void; onEnter: () => void }) {
  const { pieces, inMath, count } = fillPieces(questionShown(q).stem);
  const values = value.split(" | ");
  const set = (n: number, v: string) => {
    const next = Array.from({ length: count }, (_, i) => (i === n ? v : values[i] ?? ""));
    onChange(count === 1 ? (next[0] ?? "") : next.join(" | "));
  };
  const input = (n: number) => (
    <input
      className="blank"
      aria-label={t("practice.blank", { n: n + 1 })}
      value={values[n] ?? ""}
      size={Math.max(6, (values[n] ?? "").length + 1)}
      onChange={(e) => set(n, e.target.value)}
      onKeyDown={(e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          onEnter();
        }
      }}
    />
  );
  return (
    <div className="question-stem fill-stem">
      {pieces.map((p, i) => (p.blank === null ? <Rich key={i} className="inline" text={p.text} /> : <span key={i}>{input(p.blank)}</span>))}
      {inMath.length > 0 && (
        <span className="math-blanks">
          {inMath.map((n) => (
            <label key={n} className="math-blank">
              <span className="math-blank-no">{n + 1}</span>
              {input(n)}
            </label>
          ))}
        </span>
      )}
      {/* A stem with no blank at all still needs somewhere to answer. */}
      {pieces.every((p) => p.blank === null) && inMath.length === 0 && <span className="math-blanks">{input(0)}</span>}
    </div>
  );
}

function AnswerArea({
  q,
  value,
  locked,
  onChange,
  onEnter,
  onMove,
}: {
  q: Question;
  value: string;
  locked: boolean;
  onChange: (v: string) => void;
  onEnter: () => void;
  onMove: (step: number) => void;
}) {
  const navigate = (e: ReactKeyboardEvent) => {
    if (e.altKey && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
      e.preventDefault();
      onMove(e.key === "ArrowDown" ? 1 : -1);
      return true;
    }
    return false;
  };

  if (q.kind === "choice") {
    return (
      <ul
        className="options"
        onKeyDown={(e) => {
          if (navigate(e)) return;
          const picked = q.options[Number(e.key) - 1];
          if (!locked && /^[1-9]$/.test(e.key) && picked !== undefined) onChange(picked);
          if (e.key === "Enter") onEnter();
        }}
      >
        {q.options.map((o, i) => {
          const chosen = value === o;
          const right = q.answer !== undefined && o === q.answer;
          const cls = locked && q.answer !== undefined ? (right ? "is-right" : chosen ? "is-wrong" : "") : "";
          return (
            <li key={o}>
              <button className={`option ${cls}`} type="button" aria-pressed={chosen} disabled={locked} onClick={() => onChange(o)}>
                <span className="option-key">{i + 1}</span>
                <Rich className="inline" text={questionShown(q).shownOptions[i] ?? o} />
                {chosen && <span aria-hidden="true">✓</span>}
              </button>
            </li>
          );
        })}
      </ul>
    );
  }
  if (q.kind === "true_false") {
    return (
      <div className="tf">
        <input
          className="tf-input mono"
          aria-label={t("practice.tfHint")}
          placeholder={t("practice.tfHint")}
          value={value === "true" ? t("practice.tf.true") : value === "false" ? t("practice.tf.false") : value}
          disabled={locked}
          maxLength={8}
          onChange={(e) => {
            // Only t / f (1 / 2, 对 / 错) mean anything here: the last key typed decides, any
            // other key is ignored, and clearing the box clears the answer.
            const raw = e.target.value.trim().toLowerCase();
            const picked = TF_KEYS[raw.slice(-1)];
            if (picked) onChange(picked);
            else if (raw === "") onChange("");
          }}
          onKeyDown={(e) => {
            if (navigate(e)) return;
            if (e.key === "Enter") onEnter();
          }}
        />
        {(["true", "false"] as const).map((v) => (
          <button key={v} className="button" type="button" aria-pressed={value === v} disabled={locked} onClick={() => onChange(v)}>
            {t(`practice.tf.${v}`)}
          </button>
        ))}
      </div>
    );
  }
  const code = q.kind === "code";
  if (locked) {
    return code ? (
      <Rich className="given" text={"```" + (q.code?.language ?? "") + "\n" + value + "\n```"} />
    ) : (
      <p className="given">
        <span className="muted small">{t("practice.yourAnswerIs")}</span> {value}
      </p>
    );
  }
  return (
    <div className="stack stack-tight">
      {code && <span className="muted small mono">{q.code?.language}</span>}
      <textarea
        className={`answer-box ${code ? "code-box mono" : ""}`}
        aria-label={t("practice.yourAnswer")}
        placeholder={t(code ? "practice.codeHint" : "practice.writeHint")}
        spellCheck={!code}
        value={value}
        disabled={locked}
        rows={code ? Math.max(8, value.split("\n").length + 1) : Math.max(3, value.split("\n").length + 1)}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          if (navigate(e)) return;
          if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && !e.shiftKey) {
            e.preventDefault();
            onEnter();
            return;
          }
          if (code && e.key === "Tab") {
            e.preventDefault();
            const el = e.currentTarget;
            const { selectionStart: a, selectionEnd: b } = el;
            if (e.shiftKey) {
              const lineStart = value.lastIndexOf("\n", a - 1) + 1;
              if (value.startsWith("    ", lineStart)) {
                onChange(value.slice(0, lineStart) + value.slice(lineStart + 4));
                requestAnimationFrame(() => el.setSelectionRange(Math.max(lineStart, a - 4), Math.max(lineStart, b - 4)));
              }
            } else {
              onChange(value.slice(0, a) + "    " + value.slice(b));
              requestAnimationFrame(() => el.setSelectionRange(a + 4, a + 4));
            }
          }
        }}
      />
    </div>
  );
}

function Outcome({ q, mock }: { q: Question; mock: boolean }) {
  const a = q.attempt;
  if (!a) return null;
  if (mock) return <p className="muted small">{t("practice.savedForLater")}</p>;
  if (a.checking && a.correct === null) {
    return (
      <div className="checking" role="status">
        <AgentFace role="coach" mood="working" size={28} />
        <span>{t("practice.checking")}</span>
      </div>
    );
  }
  if (a.correct === null) {
    return <p className="muted">{a.check_failed ? t("practice.checkFailed") : t("practice.ungraded")}</p>;
  }
  const verdict = a.error_type === "unanswered" ? "unanswered" : a.correct ? "right" : "wrong";
  return (
    <div className={`feedback ${a.correct ? "is-right" : "is-wrong"}`}>
      <div className="card-row">
        <strong>
          <span aria-hidden="true">{a.correct ? "✓ " : "✗ "}</span>
          {a.revealed ? t(a.correct ? "practice.selfKnew" : "practice.selfNotYet") : t(`practice.verdict.${verdict}`)}
          {a.graded_by === "coach" && a.score !== null && q.kind !== "fill" ? ` · ${Math.round(a.score * 100)}` : ""}
        </strong>
        {!a.correct && a.error_type && a.error_type !== "none" && (
          <span className={`tag cause cause-${a.error_type}`}>{t(`practice.cause.${a.error_type}`)}</span>
        )}
        {a.checking && <span className="muted small">{t("practice.analysing")}</span>}
      </div>
      {a.run && <RunLine run={a.run} />}
      {a.feedback && <Rich text={a.feedback} />}
      {a.analysis && (
        <div className="analysis">
          <span className="muted small">{t("practice.analysis")}</span>
          <Rich text={a.analysis} />
        </div>
      )}
      <ModelAnswer q={q} />
    </div>
  );
}

/** The reference answer, the solution of a code question, and the explanation. */
function ModelAnswer({ q }: { q: Question }) {
  const shown = questionShown(q);
  return (
    <>
      {q.answer !== undefined && q.kind !== "code" && (
        <Rich text={t("practice.modelAnswer", { answer: q.kind === "true_false" ? t(`practice.tf.${q.answer}`) : asMath(shown.shownAnswer ?? q.answer) })} />
      )}
      {q.code?.solution && (
        <details open={Boolean(q.peeked && !q.attempt)}>
          <summary>{t("practice.solution")}</summary>
          <Rich text={"```" + (q.code.language || "") + "\n" + q.code.solution + "\n```"} />
        </details>
      )}
      {shown.explanation && <Rich className="muted" text={shown.explanation} />}
    </>
  );
}

/** 让 Coach 讲详细: a fuller explanation of one question, written in the background and kept with it. */
function Explain({ pid, q, onAsked }: { pid: number; q: Question; onAsked: () => void }) {
  const [open, setOpen] = useState(false);
  const [asked, setAsked] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const e = q.explained;
  const ask = () =>
    void api.explain(q.id, asked, pid).then(
      () => {
        setOpen(false);
        setProblem(null);
        onAsked();
      },
      (err: unknown) => setProblem(err instanceof Error ? err.message : String(err)),
    );
  return (
    <div className="explain">
      {e?.status === "pending" && (
        <div className="checking" role="status">
          <AgentFace role="coach" mood="working" size={28} />
          <span>{t("practice.explainWriting")}</span>
        </div>
      )}
      {e?.status === "done" && (
        <div className="analysis">
          <span className="muted small">{e.asked ? t("practice.explainedAsked", { asked: e.asked }) : t("practice.explained")}</span>
          <Rich text={e.text} />
        </div>
      )}
      {e?.status === "failed" && <p className="attention small">{t("practice.explainFailed")}</p>}
      {e?.status !== "pending" &&
        (open ? (
          <div className="card-row explain-ask">
            <input
              className="input"
              value={asked}
              maxLength={500}
              placeholder={t("practice.explainPlaceholder")}
              aria-label={t("practice.explainPlaceholder")}
              onChange={(ev) => setAsked(ev.target.value)}
              onKeyDown={(ev) => {
                if (ev.key === "Enter") ask();
              }}
            />
            <button className="button button-primary" type="button" onClick={ask}>
              {t("practice.explainGo")}
            </button>
          </div>
        ) : (
          <button className="link-button small" type="button" onClick={() => setOpen(true)}>
            {e?.status === "done" ? t("practice.explainMore") : t("practice.explainAsk")}
          </button>
        ))}
      {problem && <p className="attention small">{problem}</p>}
    </div>
  );
}

function RunLine({ run }: { run: NonNullable<NonNullable<Question["attempt"]>["run"]> }) {
  if (!run.ran) return <p className="muted small">{t(run.error === "disabled" ? "practice.run.disabled" : "practice.run.none")}</p>;
  return (
    <details className="run">
      <summary>
        {t("practice.run.passed", { passed: run.passed, total: run.total })}
        {run.error ? ` · ${t(`practice.run.${run.error.startsWith("exit") ? "crash" : run.error}`)}` : ""}
      </summary>
      <pre className="mono">{run.output || t("practice.run.noOutput")}</pre>
    </details>
  );
}

function Summary({ p }: { p: Practice }) {
  const attempts = p.questions.map((q) => q.attempt);
  const wrong = attempts.filter((a) => a && a.correct === false && a.error_type === "misconception").length;
  const careless = attempts.filter((a) => a?.error_type === "careless").length;
  const skipped = attempts.filter((a) => !a || a.error_type === "unanswered").length;
  return (
    <div className="card result-card">
      <span className="score">{Math.round(p.score ?? 0)}</span>
      <p className="summary">
        {wrong === 0 && careless === 0 && skipped === 0
          ? t("practice.result.clean")
          : t("practice.result.breakdown", { wrong, careless, skipped })}
      </p>
      {p.checking > 0 && <p className="muted small">{t("practice.coachChecking", { n: p.checking })}</p>}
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

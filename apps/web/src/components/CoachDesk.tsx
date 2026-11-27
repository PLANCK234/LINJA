import { useEffect, useState } from "react";
import { api, type LearnCourse } from "../api";
import { t } from "../i18n";
import { useData } from "../useData";
import { RichInline } from "./Rich";

/* The top of the Courses page (REQUIREMENTS §4.10.3, 2026-11-27): which courses the Coach
 * organises, as ticks the student sets (nothing is ticked for a course not decided yet) and can
 * change any time; a stop button on every course being organised; and a line to tell the Coach what
 * the student wants in their own words (Main turns the words into what LINJA does). */

export function CoachDesk({ onChanged }: { onChanged: () => void }) {
  const choice = useData(api.learnChoice, []);
  const chat = useData(api.petChat, []);
  const [ticked, setTicked] = useState<number[] | null>(null);
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const courses: LearnCourse[] = choice.data?.courses ?? [];
  const undecided = courses.some((c) => c.learn === null);
  const working = courses.filter((c) => c.working);
  const chosen = ticked ?? courses.filter((c) => c.learn === 1).map((c) => c.id);
  const answer = sent === null ? null : (chat.data ?? []).find((l) => l.id > sent && l.speaker === "pet");
  const waiting = sent !== null && (!answer || answer.status === "pending");
  const shown = open || undecided;

  useEffect(() => {
    if (!waiting && working.length === 0) return undefined;
    const timer = window.setInterval(() => {
      chat.reload();
      choice.reload();
    }, 3000);
    return () => window.clearInterval(timer);
  }, [waiting, working.length, chat, choice]);

  const fail = (e: unknown) => setError(t("error.generic", { detail: e instanceof Error ? e.message : String(e) }));
  const run = (work: Promise<unknown>) => {
    setBusy(true);
    setError(null);
    void work
      .then(() => {
        setTicked(null);
        choice.reload();
        onChanged();
      }, fail)
      .finally(() => setBusy(false));
  };
  const say = () => {
    if (!text.trim()) return;
    setBusy(true);
    setError(null);
    const last = Math.max(0, ...(chat.data ?? []).map((l) => l.id));
    void api
      .homeSay(text.trim())
      .then(() => {
        setSent(last);
        setText("");
        chat.reload();
        onChanged();
      }, fail)
      .finally(() => setBusy(false));
  };

  return (
    <section className="card stack coach-desk" aria-labelledby="coach-desk">
      <h2 id="coach-desk">{t("coachDesk.title")}</h2>
      {working.map((c) => (
        <div key={c.id} className="card-row coach-working" role="status">
          <span>{t("coachDesk.working", { code: c.code })}</span>
          <button className="button" type="button" disabled={busy} onClick={() => run(api.stopLearning(c.id))}>
            {t("coachDesk.stop")}
          </button>
        </div>
      ))}
      {courses.length > 0 && !shown && (
        <div className="card-row">
          <span className="muted small">
            {t("coachDesk.summary", { names: courses.filter((c) => c.learn === 1).map((c) => c.code).join(t("list.sep")) || t("coachDesk.noneChosen") })}
          </span>
          <button className="button" type="button" onClick={() => setOpen(true)}>
            {t("coachDesk.change")}
          </button>
        </div>
      )}
      {courses.length > 0 && shown && (
        <fieldset className="stack stack-tight">
          <legend>{t("coachDesk.which")}</legend>
          <p className="muted small">{t("coachDesk.whichHint")}</p>
          <div className="choice-list">
            {courses.map((c) => (
              <label key={c.id} className="choice">
                <input
                  type="checkbox"
                  checked={chosen.includes(c.id)}
                  onChange={(e) => setTicked(e.target.checked ? [...chosen, c.id] : chosen.filter((x) => x !== c.id))}
                />
                <span>
                  <strong>{c.code}</strong> {c.name}
                  <span className="muted small">
                    {" "}
                    · {t("coachDesk.files", { n: c.files })}
                    {c.learn === null && ` · ${t("coachDesk.undecided")}`}
                  </span>
                </span>
              </label>
            ))}
          </div>
          <div className="card-row">
            <button className="button button-primary" type="button" disabled={busy} onClick={() => run(api.chooseLearning(chosen, courses.map((c) => c.id)).then(() => setOpen(false)))}>
              {t("coachDesk.save", { n: chosen.length })}
            </button>
            {!undecided && (
              <button className="button" type="button" onClick={() => (setTicked(null), setOpen(false))}>
                {t("coachDesk.cancel")}
              </button>
            )}
          </div>
        </fieldset>
      )}
      <form
        className="chat-form"
        onSubmit={(e) => {
          e.preventDefault();
          say();
        }}
      >
        <input className="input" value={text} maxLength={2000} placeholder={t("coachDesk.placeholder")} aria-label={t("coachDesk.placeholder")} onChange={(e) => setText(e.target.value)} disabled={busy} />
        <button className="button button-primary" type="submit" disabled={busy || !text.trim()}>
          {t("pet.chat.send")}
        </button>
      </form>
      {sent !== null && (
        <p className={answer?.status === "failed" ? "pet-wrong small" : "small"} role="status">
          {waiting ? t("coachDesk.thinking") : answer?.status === "failed" ? t("pet.chat.failed", { why: answer.body ?? "" }) : <RichInline text={answer?.body ?? ""} />}
        </p>
      )}
      {error && (
        <p className="pet-wrong small" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}

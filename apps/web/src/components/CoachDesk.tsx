import { useEffect, useState } from "react";
import { api } from "../api";
import { t } from "../i18n";
import { useData } from "../useData";
import { RichInline } from "./Rich";

/* The top of the Courses page (REQUIREMENTS §4.10.3, 2026-11-27): the Coach asks which courses to
 * organise, as a multiple-choice question with nothing ticked, and takes what the student wants in
 * their own words (Main turns the words into what LINJA does, as on the home page). */

export function CoachDesk({ onChanged }: { onChanged: () => void }) {
  const choice = useData(api.learnChoice, []);
  const chat = useData(api.petChat, []);
  const [ticked, setTicked] = useState<number[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const ask = choice.data?.ask ?? [];
  const answer = sent === null ? null : (chat.data ?? []).find((l) => l.id > sent && l.speaker === "pet");
  const waiting = sent !== null && (!answer || answer.status === "pending");

  useEffect(() => {
    if (!waiting) return undefined;
    const timer = window.setInterval(chat.reload, 1500);
    return () => window.clearInterval(timer);
  }, [waiting, chat.reload]);

  const fail = (e: unknown) => setError(t("error.generic", { detail: e instanceof Error ? e.message : String(e) }));
  const decide = (chosen: number[]) => {
    setBusy(true);
    setError(null);
    void api
      .chooseLearning(chosen, ask.map((c) => c.id))
      .then(() => {
        setTicked([]);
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
      {ask.length > 0 && (
        <fieldset className="stack stack-tight">
          <legend>{t("coachDesk.which")}</legend>
          <p className="muted small">{t("coachDesk.whichHint")}</p>
          <div className="choice-list">
            {ask.map((c) => (
              <label key={c.id} className="choice">
                <input
                  type="checkbox"
                  checked={ticked.includes(c.id)}
                  onChange={(e) => setTicked(e.target.checked ? [...ticked, c.id] : ticked.filter((x) => x !== c.id))}
                />
                <span>
                  <strong>{c.code}</strong> {c.name}
                  <span className="muted small"> · {t("coachDesk.files", { n: c.files })}</span>
                </span>
              </label>
            ))}
          </div>
          <div className="card-row">
            <button className="button button-primary" type="button" disabled={busy || ticked.length === 0} onClick={() => decide(ticked)}>
              {t("coachDesk.organise", { n: ticked.length })}
            </button>
            <button className="button" type="button" disabled={busy} onClick={() => decide([])}>
              {t("coachDesk.none")}
            </button>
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

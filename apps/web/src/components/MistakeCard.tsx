import { useId, useRef, useState } from "react";
import { api, type Question } from "../api";
import { inLang, localTime, t } from "../i18n";
import { questionShown } from "../question";
import { asMath, Rich, RichInline } from "./Rich";

export function SaveMistake({ pid, q, onSaved }: { pid: number; q: Question; onSaved: () => void }) {
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.saveMistake(pid, q.id);
      setSaved(true);
      onSaved();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  return <div className="stack stack-tight">
    <div className="card-row">
      <button className="button" type="button" disabled={busy || saved || q.saved_to_mistakes} onClick={() => void save()}>
        {t(saved || q.saved_to_mistakes ? "mistakes.saved" : busy ? "mistakes.saving" : "mistakes.save")}
      </button>
      {(saved || q.saved_to_mistakes) && <span className="muted small">{t("mistakes.savedHint")}</span>}
    </div>
    {error && <p role="status" className="small">{t("mistakes.saveFailed", { detail: error })}</p>}
  </div>;
}

export function MistakeCard({ question, onChanged }: { question: Question; onChanged: () => void }) {
  const q = questionShown(question);
  const d = q.detail && inLang(q.detail);
  const id = useId();
  const toggle = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const retry = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.retryMistake(q.id);
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  return <li className="card stack">
    <Rich text={q.stem} />
    {q.shownOptions.length > 0 && <ol>{q.shownOptions.map((o, i) => <li key={i}><Rich text={o} /></li>)}</ol>}
    <p className="muted small">{d?.summary || q.analysis || q.point || t("mistakes.noSummary")}</p>
    <span className="muted small">{t("mistakes.due", { due: localTime(q.review_due) })}</span>
    {d?.status === "pending" && <p role="status" className="small">{t("mistakes.generating")}</p>}
    {d?.status === "failed" && <p role="status" className="small">{t("mistakes.generateFailed", { detail: d.error })}</p>}
    {(!d || d.status === "failed") && <button type="button" className="button" disabled={busy} onClick={() => void retry()}>
      {t(busy ? "mistakes.saving" : d ? "mistakes.retry" : "mistakes.generate")}
    </button>}
    {error && <p role="status" className="small">{t("mistakes.saveFailed", { detail: error })}</p>}
    <button ref={toggle} type="button" className="link-button" aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)}>
      {t(open ? "mistakes.collapse" : "mistakes.expand")}
    </button>
    {open && <div id={id} className="stack">
      <RichInline text={t("mistakes.answer", { answer: asMath(q.shownAnswer ?? "") })} />
      {q.code?.example && <Rich text={`\`\`\`${q.code.language}\n${q.code.example}\n\`\`\``} />}
      {q.code?.solution && <Rich text={`\`\`\`${q.code.language}\n${q.code.solution}\n\`\`\``} />}
      {q.explanation && <Rich text={q.explanation} />}
      {d?.status === "done" && <>
        <h3>{t("mistakes.lesson")}</h3>
        <Rich text={d.lesson} />
        <h3>{t("mistakes.variants")}</h3>
        {d.variants.map((v, i) => <section key={i} className="card stack stack-tight">
          <h4>{t("mistakes.variant", { n: i + 1 })} · {t(`practice.type.${v.kind}`)}</h4>
          <Rich text={v.stem} />
          {v.options.length > 0 && <ol>{v.options.map((o, n) => <li key={n}><Rich text={o} /></li>)}</ol>}
          {v.example && <Rich text={`\`\`\`${v.language}\n${v.example}\n\`\`\``} />}
          {v.starter && <Rich text={`\`\`\`${v.language}\n${v.starter}\n\`\`\``} />}
          {v.kind === "code" && !v.verified && <p className="muted small">{t("mistakes.unverified")}</p>}
          <details>
            <summary>{t("mistakes.variantAnswer")}</summary>
            <div className="stack stack-tight">
              <Rich text={v.kind === "true_false" ? t(`practice.tf.${v.answer.toLowerCase()}`) : v.answer} />
              {v.solution && <Rich text={`\`\`\`${v.language}\n${v.solution}\n\`\`\``} />}
              <Rich text={v.explanation} />
            </div>
          </details>
        </section>)}
        <button type="button" className="link-button" onClick={() => { setOpen(false); toggle.current?.focus(); }}>{t("mistakes.collapse")}</button>
      </>}
    </div>}
  </li>;
}

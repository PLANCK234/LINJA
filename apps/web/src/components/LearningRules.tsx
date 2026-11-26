import { useState } from "react";
import { api, type Param } from "../api";
import { localTime, t } from "../i18n";
import { useData } from "../useData";

/* "学习规则" (REQUIREMENTS §4.1 Main 能调控软件, DESIGN 自学课程与跳过): every rule Main may tune,
 * who set it and why, and the changes with an undo. The student can set any of them here. */

const show = (v: unknown): string => (Array.isArray(v) ? v.join(", ") : String(v));

export function LearningRules() {
  const { data, reload } = useData(api.params, []);
  const [note, setNote] = useState<string | null>(null);
  if (!data) return null;
  const run = (p: Promise<unknown>) =>
    void p.then(
      () => {
        setNote(t("settings.saved"));
        reload();
      },
      (e: unknown) => setNote(t("error.generic", { detail: e instanceof Error ? e.message : String(e) })),
    );
  return (
    <section className="section" aria-labelledby="rules">
      <h2 id="rules">{t("rules.title")}</h2>
      <p className="muted small">{t("rules.hint")}</p>
      <div className="card stack stack-tight">
        <ul className="rules">
          {data.params.map((p) => (
            <Rule key={p.key} p={p} languages={data.languages} onSave={(v) => run(api.setParam(p.key, v))} />
          ))}
        </ul>
        {note && <span role="status">{note}</span>}
      </div>
      {data.changes.length > 0 && (
        <details className="section">
          <summary>{t("rules.changes", { n: data.changes.length })}</summary>
          <ul className="group">
            {data.changes.map((c) => (
              <li key={c.id} className="row">
                <div className="row-main">
                  <span>
                    {t(`rules.key.${c.key}`)}: {c.old === null ? t("rules.default") : show(c.old)} → {show(c.new)}
                  </span>
                  <span className="row-meta">
                    {t(`rules.by.${c.by}`)} · {localTime(c.at)}
                    {c.why ? ` · ${c.why}` : ""}
                  </span>
                </div>
                {c.undone ? (
                  <span className="row-end muted small">{t("rules.undone")}</span>
                ) : (
                  <button className="button row-end" type="button" onClick={() => run(api.undoParam(c.id))}>
                    {t("rules.undo")}
                  </button>
                )}
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

function Rule({ p, languages, onSave }: { p: Param; languages: string[]; onSave: (v: unknown) => void }) {
  const [text, setText] = useState(show(p.value));
  const parsed = (): unknown => {
    if (p.kind === "int") return Number(text);
    const parts = text.split(/[,，\s]+/).filter(Boolean);
    return p.kind === "intlist" ? parts.map(Number) : parts;
  };
  return (
    <li className="rule">
      <label className="stack stack-tight">
        <span>{t(`rules.key.${p.key}`)}</span>
        <span className="muted small">
          {t(`rules.by.${p.by}`)}
          {p.why ? ` · ${p.why}` : ""}
          {p.kind === "langs" ? ` · ${languages.join(", ")}` : p.kind === "int" ? ` · ${p.min}–${p.max}` : ""}
        </span>
      </label>
      <form
        className="chat-form"
        onSubmit={(e) => {
          e.preventDefault();
          onSave(parsed());
        }}
      >
        <input className="input" value={text} aria-label={t(`rules.key.${p.key}`)} onChange={(e) => setText(e.target.value)} inputMode={p.kind === "langs" ? "text" : "numeric"} />
        <button className="button" type="submit" disabled={text === show(p.value)}>
          {t("rules.save")}
        </button>
      </form>
    </li>
  );
}

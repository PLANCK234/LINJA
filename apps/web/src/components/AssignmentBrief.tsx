import { type ReactElement, useEffect, useState } from "react";
import { api, type Brief, type Spans } from "../api";
import { localTime, t } from "../i18n";
import { useData } from "../useData";
import { AgentFace } from "./AgentFace";
import { OpenFolder } from "./OpenFolder";

/** The assignment as a formatted brief (REQUIREMENTS §4.9.1, DESIGN "作业说明卡片"):
 * countdown, English text with a one-click Chinese version, highlighter marks, and
 * folders for the attachments and the AI's versions. */
export function AssignmentBrief({ id }: { id: number }) {
  const { data, reload } = useData(() => api.brief(id), [id]);
  const [lang, setLang] = useState<"en" | "zh">("en");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  if (!data) return <p className="loading">{t("loading")}</p>;

  const toChinese = () => {
    setLang("zh");
    if (data.zh || busy) return;
    setBusy(true);
    setProblem(null);
    api
      .translate(id)
      .then(reload)
      .catch((e: unknown) => setProblem(t("brief.translateFailed", { detail: e instanceof Error ? e.message : String(e) })))
      .finally(() => setBusy(false));
  };
  const shown = lang === "zh" ? data.zh : data.en;

  return (
    <div className="stack">
      <BriefHero b={data} />
      <article className="card brief">
        <div className="card-row">
          <span className="muted small">{t("brief.highlightHint")}</span>
          <div className="segmented" role="group" aria-label={t("brief.language")}>
            <button type="button" aria-pressed={lang === "en"} onClick={() => setLang("en")}>
              EN
            </button>
            <button type="button" aria-pressed={lang === "zh"} onClick={toChinese}>
              中文
            </button>
          </div>
        </div>
        {lang === "zh" && !data.zh ? (
          <div className="translating">
            <AgentFace role="coach" mood={busy ? "working" : "idle"} size={40} />
            <span>{problem ?? t("brief.translating")}</span>
          </div>
        ) : (
          shown && <Highlighted text={shown.text} spans={shown.highlights} />
        )}
      </article>

      <div className="brief-folders">
        <section className="card">
          <div className="card-row">
            <h2>{t("brief.attachments")}</h2>
            <OpenFolder kind="assignment" id={id} area="attachments" />
          </div>
          {data.attachments.length === 0 ? (
            <p className="muted">{t("brief.noAttachments")}</p>
          ) : (
            <ul className="file-list">
              {data.attachments.map((f) => (
                <li key={f.name}>
                  <span className="file-name">{f.name}</span>
                  <span className="muted small">{size(f.size)}</span>
                </li>
              ))}
            </ul>
          )}
          <p className="muted small">{t("brief.readOnly")}</p>
        </section>
        <section className="card">
          <div className="card-row">
            <h2>{t("brief.aiVersions")}</h2>
            <OpenFolder kind="assignment" id={id} area="ai" />
          </div>
          {data.ai_versions.length === 0 ? (
            <p className="muted">{t("brief.noAiVersions")}</p>
          ) : (
            <ul className="file-list">
              {data.ai_versions.map((v) => (
                <li key={v.id}>
                  <span className="file-name">{t("detail.version", { n: v.version })}</span>
                  <span className="muted small">{t("brief.files", { n: v.files })} · {localTime(v.created_at)}</span>
                </li>
              ))}
            </ul>
          )}
          <div className="card-row">
            <span className="muted small">{t("brief.mineHint")}</span>
            <OpenFolder kind="assignment" id={id} area="mine" label={t("brief.openMine")} />
          </div>
        </section>
      </div>
    </div>
  );
}

function BriefHero({ b }: { b: Brief }) {
  return (
    <div className="brief-hero">
      <div className="stack stack-tight">
        <span className="hero-muted">{b.due_at ? t("brief.dueAt", { due: localTime(b.due_at) }) : t("detail.noDue")}</span>
        {b.due_at && <Countdown iso={b.due_at} />}
        <div className="chips">
          {b.submission_types.map((s) => (
            <span key={s} className="chip">
              {t(`brief.type.${s}`) === `brief.type.${s}` ? s : t(`brief.type.${s}`)}
            </span>
          ))}
          <span className="chip">
            {b.allowed_attempts === null || b.allowed_attempts === -1
              ? t("brief.attemptsUnlimited")
              : t("brief.attempts", { n: b.allowed_attempts })}
          </span>
        </div>
      </div>
      {b.html_url && (
        <a className="button button-large" href={b.html_url} target="_blank" rel="noreferrer">
          {t("brief.openCanvas")}
        </a>
      )}
    </div>
  );
}

function Countdown({ iso }: { iso: string }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 30_000);
    return () => window.clearInterval(timer);
  }, []);
  const ms = new Date(iso).getTime() - now;
  if (ms <= 0) return <span className="hero-number">{t("brief.overdue")}</span>;
  const days = Math.floor(ms / 86_400_000);
  const hours = Math.floor((ms % 86_400_000) / 3_600_000);
  const minutes = Math.floor((ms % 3_600_000) / 60_000);
  return (
    <span className={`hero-number${ms < 3 * 3_600_000 ? " countdown-urgent" : ""}`}>
      {days > 0 ? t("brief.leftDays", { d: days, h: hours }) : t("brief.leftHours", { h: hours, m: minutes })}
    </span>
  );
}

/** Text with highlighter marks; spans are character offsets from the backend. */
export function Highlighted({ text, spans }: { text: string; spans: Spans }) {
  const parts: ReactElement[] = [];
  let at = 0;
  spans.forEach(([s, e], i) => {
    if (s > at) parts.push(<span key={`t${i}`}>{text.slice(at, s)}</span>);
    parts.push(
      <mark key={`m${i}`} className="hl" style={{ animationDelay: `${Math.min(i, 12) * 80}ms` }}>
        {text.slice(s, e)}
      </mark>,
    );
    at = e;
  });
  if (at < text.length) parts.push(<span key="end">{text.slice(at)}</span>);
  return <div className="brief-text">{parts}</div>;
}

function size(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

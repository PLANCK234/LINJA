import { Rich } from "./Rich";
import { useEffect, useState } from "react";
import { api, type Brief } from "../api";
import { localTime, t, useLang } from "../i18n";
import { useData } from "../useData";
import { AgentFace } from "./AgentFace";
import { openFile } from "../viewer";
import { OpenFolder } from "./OpenFolder";

/** The assignment as a formatted brief (REQUIREMENTS §4.9.1, DESIGN "作业说明卡片"):
 * countdown, English text with a one-click Chinese version, highlighter marks, and
 * folders for the attachments and the AI's versions. */
export function AssignmentBrief({ id }: { id: number }) {
  const { data, reload } = useData(() => api.brief(id), [id]);
  const global = useLang();
  // Follows the interface; the two buttons look at the other version of this text only.
  const [chosen, setChosen] = useState<"en" | "zh" | null>(null);
  const lang = chosen ?? global;
  useEffect(() => {
    setChosen(null);
  }, [global]);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  if (!data) return <p className="loading">{t("loading")}</p>;

  const toChinese = () => {
    setChosen("zh");
    if (data.zh || busy) return;
    setBusy(true);
    setProblem(null);
    api
      .translate(id)
      .then(reload)
      .catch((e: unknown) => setProblem(t("brief.translateFailed", { detail: e instanceof Error ? e.message : String(e) })))
      .finally(() => setBusy(false));
  };
  const shown = lang === "zh" ? (data.zh ?? data.en) : data.en;

  return (
    <div className="stack">
      <BriefHero b={data} />
      <article className="card brief">
        <div className="card-row">
          <span className="muted small">{t("brief.highlightHint")}</span>
          <div className="segmented" role="group" aria-label={t("brief.language")}>
            <button type="button" aria-pressed={lang === "en"} onClick={() => setChosen("en")}>
              EN
            </button>
            <button type="button" aria-pressed={lang === "zh"} onClick={toChinese}>
              中文
            </button>
          </div>
        </div>
        {lang === "zh" && !data.zh && (chosen === "zh" || busy) ? (
          <div className="translating">
            <AgentFace role="translator" mood={busy ? "working" : "idle"} size={40} />
            <span>{problem ?? t("brief.translating")}</span>
          </div>
        ) : (
          shown && <Rich className="brief-text" text={shown.text} spans={shown.highlights} />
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
                  <button type="button" className="file-link" onClick={() => openFile(f.name, { kind: "assignment", id, area: "attachments", path: f.name })}>
                    {f.name}
                  </button>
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
          {data.ai_versions.length === 0 ? <p className="muted">{t("brief.noAiVersions")}</p> : <AiFiles id={id} />}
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

function size(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

/** The AI's work as a file list; any file opens in the viewer. */
function AiFiles({ id }: { id: number }) {
  const { data } = useData(() => api.areaFiles(id, "ai"), [id]);
  if (!data) return <p className="loading">{t("loading")}</p>;
  const shown = data.slice(0, 60);
  return (
    <ul className="file-list">
      {shown.map((f) => (
        <li key={f.path}>
          <button type="button" className="file-link" onClick={() => openFile(f.path.split("/").pop() ?? f.path, { kind: "assignment", id, area: "ai", path: f.path })}>
            {f.path.replace(/^v\d+\//, "")}
          </button>
          <span className="muted small">{size(f.size)}</span>
        </li>
      ))}
      {data.length > shown.length && <li className="muted small">{t("brief.moreFiles", { n: data.length - shown.length })}</li>}
    </ul>
  );
}

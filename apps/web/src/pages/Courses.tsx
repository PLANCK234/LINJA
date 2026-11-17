import { useMemo, useState } from "react";
import { api, type Course, type Knowledge, type Library, type Question } from "../api";
import { localTime, t } from "../i18n";
import { useData } from "../useData";
import { Feedback } from "./Feedback";

/** Course cards: library, knowledge base and what is due for review (DESIGN "课程"). */
export function CoursesPage() {
  const { data, error, authError } = useData(api.courses, []);
  if (!data) return <Feedback error={error} authError={authError} />;
  return (
    <div>
      <h1>{t("courses.title")}</h1>
      <p className="summary">{t("courses.summary")}</p>
      {data.length === 0 ? (
        <p className="muted section">{t("courses.empty")}</p>
      ) : (
        <div className="course-grid section">
          {data.map((c) => (
            <CourseCard key={c.id} c={c} />
          ))}
        </div>
      )}
    </div>
  );
}

function CourseCard({ c }: { c: Course }) {
  return (
    <a className="card course-card" href={`#/courses/${c.id}`}>
      <span className="muted small">{c.term}</span>
      <h2>{c.code}</h2>
      <span className="muted">{c.name}</span>
      <div className="stats">
        <Stat value={c.files} label={t("courses.stat.files")} />
        <Stat value={c.points} label={t("courses.stat.points")} />
        <Stat value={c.questions} label={t("courses.stat.questions")} />
        <Stat value={c.reviews_due} label={t("courses.stat.reviews")} />
      </div>
      {c.learning === "running" || c.learning === "pending" ? (
        <span className="status">
          <span className="dot dot-filled dot-breathing" aria-hidden="true" />
          {t("courses.learning")}
        </span>
      ) : null}
    </a>
  );
}

function Stat({ value, label }: { value: number; label: string }) {
  return (
    <span className="stat">
      <span className="stat-value">{value}</span>
      <span className="muted small">{label}</span>
    </span>
  );
}

const TABS = ["library", "knowledge", "practice", "mistakes"] as const;
type Tab = (typeof TABS)[number];

export function CoursePage({ id }: { id: number }) {
  const [tab, setTab] = useState<Tab>("library");
  const lib = useData(() => api.library(id), [id]);
  if (!lib.data) return <Feedback error={lib.error} authError={lib.authError} />;
  return (
    <div>
      <p className="small">
        <a href="#/courses">{t("course.back")}</a>
      </p>
      <h1>{lib.data.course.code}</h1>
      <p className="muted">{lib.data.course.name}</p>
      <div className="section">
        <div className="segmented" role="tablist">
          {TABS.map((name) => (
            <button key={name} role="tab" type="button" aria-selected={tab === name} onClick={() => setTab(name)}>
              {t(`course.tab.${name}`)}
            </button>
          ))}
        </div>
      </div>
      <div className="section" role="tabpanel">
        {tab === "library" && <LibraryTab lib={lib.data} />}
        {tab === "knowledge" && <KnowledgeTab id={id} />}
        {tab === "practice" && <PracticeTab id={id} />}
        {tab === "mistakes" && <MistakesTab id={id} />}
      </div>
    </div>
  );
}

function LibraryTab({ lib }: { lib: Library }) {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState<number | null>(null);
  const files = useMemo(() => {
    const q = query.trim().toLowerCase();
    return q ? lib.files.filter((f) => `${f.title} ${f.location}`.toLowerCase().includes(q)) : lib.files;
  }, [lib.files, query]);
  if (lib.files.length === 0) return <p className="muted">{t("library.empty")}</p>;
  return (
    <div className="stack">
      <p className="muted small">
        {t("library.where")} <span className="mono">{lib.root}</span>
      </p>
      <input
        className="input search"
        type="search"
        placeholder={t("library.search")}
        aria-label={t("library.search")}
        value={query}
        onChange={(e) => setQuery(e.target.value)}
      />
      {lib.categories.map((cat) => {
        const group = files.filter((f) => f.category === cat.id);
        if (group.length === 0) return null;
        return (
          <section key={cat.id} className="stack stack-tight">
            <h2>
              {cat.name} <span className="muted small">{group.length}</span>
            </h2>
            <div className="group">
              {group.map((f) => (
                <div key={f.id} className="row">
                  <div className="row-main">
                    <span className={f.skipped_reason ? "muted" : undefined}>{f.title}</span>
                    <span className="row-meta">
                      {[f.location, localTime(f.updated_at), f.version > 1 ? t("library.version", { n: f.version }) : ""]
                        .filter(Boolean)
                        .join(" · ")}
                      {f.skipped_reason && ` · ${t(`library.skipped.${f.skipped_reason}`)}`}
                    </span>
                    {open === f.id && <Preview id={f.id} />}
                  </div>
                  {f.has_text && (
                    <span className="row-end">
                      <button className="button" type="button" onClick={() => setOpen(open === f.id ? null : f.id)}>
                        {open === f.id ? t("library.close") : t("library.read")}
                      </button>
                    </span>
                  )}
                </div>
              ))}
            </div>
          </section>
        );
      })}
    </div>
  );
}

function Preview({ id }: { id: number }) {
  const { data } = useData(() => api.libraryPreview(id), [id]);
  if (!data) return <p className="loading">{t("loading")}</p>;
  return (
    <div className="stack stack-tight">
      <div className="doc">{data.text}</div>
      {data.truncated && <p className="muted small">{t("library.truncated")}</p>}
    </div>
  );
}

function KnowledgeTab({ id }: { id: number }) {
  const { data, error, authError } = useData(() => api.knowledge(id), [id]);
  const [chapter, setChapter] = useState(0);
  const [note, setNote] = useState<string | null>(null);
  if (!data) return <Feedback error={error} authError={authError} />;
  const more = () => void api.learn(id).then(() => setNote(t("knowledge.queued")));
  const latest = data.batches[0];
  return (
    <div className="stack">
      <div className="card-row">
        <span className="muted">
          {latest ? t(`knowledge.batch.${latest.status}`, { points: latest.points_added, questions: latest.questions_added }) : ""}
        </span>
        <button className="button button-primary" type="button" onClick={more}>
          {t("knowledge.more")}
        </button>
      </div>
      {note && <p role="status">{note}</p>}
      {data.chapters.length === 0 ? (
        <p className="muted">{t("knowledge.empty")}</p>
      ) : (
        <Reader data={data} chapter={Math.min(chapter, data.chapters.length - 1)} onChapter={setChapter} />
      )}
    </div>
  );
}

function Reader({ data, chapter, onChapter }: { data: Knowledge; chapter: number; onChapter: (i: number) => void }) {
  const current = data.chapters[chapter];
  return (
    <div className="reader">
      <nav className="toc" aria-label={t("knowledge.chapters")}>
        {data.chapters.map((c, i) => (
          <button key={c.name} type="button" aria-current={i === chapter} onClick={() => onChapter(i)}>
            {c.name || t("knowledge.noChapter")}
          </button>
        ))}
      </nav>
      {current && (
        <article className="article">
          {current.points.map((p) => (
            <section key={p.id} className="stack stack-tight">
              <h2>{p.title}</h2>
              <span className="importance small" aria-label={t("knowledge.importance", { n: p.importance })}>
                {"●".repeat(p.importance)}
                {"○".repeat(3 - p.importance)}
              </span>
              <div className="prose">{p.body}</div>
              <span className="muted small">{t("knowledge.source", { source: p.source_hint || "-", n: p.questions })}</span>
            </section>
          ))}
        </article>
      )}
    </div>
  );
}

function PracticeTab({ id }: { id: number }) {
  const { data } = useData(() => api.knowledge(id), [id]);
  const [error, setError] = useState<string | null>(null);
  const go = (body: Parameters<typeof api.startPractice>[0]) =>
    void api
      .startPractice(body)
      .then((p) => {
        window.location.hash = `#/practice/${p.id}`;
      })
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)));
  return (
    <div className="stack">
      <div className="card">
        <h2>{t("practice.mock")}</h2>
        <p className="muted">{t("practice.mockHint")}</p>
        <div>
          <button className="button button-primary" type="button" onClick={() => go({ kind: "mock", course_id: id, count: 20, time_limit_min: 45 })}>
            {t("practice.startMock")}
          </button>
        </div>
      </div>
      <div className="group">
        {(data?.chapters ?? []).map((c) => (
          <div key={c.name} className="row">
            <div className="row-main">
              <span>{c.name || t("knowledge.noChapter")}</span>
              <span className="row-meta">{t("practice.chapterCount", { n: c.points.reduce((s, p) => s + p.questions, 0) })}</span>
            </div>
            <span className="row-end">
              <button className="button" type="button" onClick={() => go({ kind: "chapter", course_id: id, chapter: c.name, count: 15 })}>
                {t("practice.startChapter")}
              </button>
            </span>
          </div>
        ))}
      </div>
      {error && <p role="status">{t("error.generic", { detail: error })}</p>}
    </div>
  );
}

function MistakesTab({ id }: { id: number }) {
  const { data, error, authError } = useData(() => api.mistakes(id), [id]);
  if (!data) return <Feedback error={error} authError={authError} />;
  if (data.length === 0) return <p className="muted">{t("mistakes.empty")}</p>;
  const byPoint = new Map<string, Question[]>();
  for (const q of data) byPoint.set(q.point, [...(byPoint.get(q.point) ?? []), q]);
  return (
    <div className="stack">
      {[...byPoint.entries()].map(([point, qs]) => (
        <section key={point} className="stack stack-tight">
          <h2>{point}</h2>
          <ul className="group">
            {qs.map((q) => (
              <li key={q.id} className="row">
                <div className="row-main">
                  <span className="prose">{q.stem}</span>
                  <span className="row-meta">
                    {t("mistakes.answer", { answer: q.answer ?? "" })} · {t("mistakes.due", { due: localTime(q.review_due) })}
                  </span>
                </div>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

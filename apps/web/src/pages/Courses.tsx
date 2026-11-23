import { asMath, Rich, RichInline } from "../components/Rich";
import { useCallback, useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { api, inShell, type Course, type Exam, type Knowledge, type Library, type Question, type WeeklyPack } from "../api";
import { byTerm, CourseMenu, HistoryPanel, SortableCourses } from "../components/CourseList";
import { OpenFolder } from "../components/OpenFolder";
import { openFile } from "../viewer";
import { localDate, localTime, t } from "../i18n";
import { useData } from "../useData";
import { Feedback } from "./Feedback";

/** Course cards by term (DESIGN "课程", 课程列表的交互): click opens the course window,
 * a long press reorders, right click shows the actions, history holds earlier terms. */
export function CoursesPage() {
  const { data, error, authError, reload } = useData(api.courses, []);
  const [menu, setMenu] = useState<{ course: Course; x: number; y: number } | null>(null);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const closeMenu = useCallback(() => setMenu(null), []);
  const closeHistory = useCallback(() => setHistoryOpen(false), []);
  if (!data) return <Feedback error={error} authError={authError} />;
  const groups = byTerm(data);
  const saveOrder = (term: string, ids: number[]) => {
    // The whole list in its new order: this term reordered, the others as they were.
    const all = groups.flatMap((g) => (g.term === term ? ids : g.items.map((c) => c.id)));
    void api.orderCourses(all).then(reload);
  };
  const openMenu = (course: Course, x: number, y: number) => setMenu({ course, x, y });
  return (
    <div>
      <h1>{t("courses.title")}</h1>
      <p className="summary">{t("courses.summary")}</p>
      {note && (
        <p className="notice" role="status">
          {note}
        </p>
      )}
      {data.length === 0 ? (
        <p className="muted section">{t("courses.empty")}</p>
      ) : (
        groups.map((g) => (
          <section key={g.term} className="section stack stack-tight" aria-label={g.term || t("courses.noTerm")}>
            <h2 className="term-head">{g.term || t("courses.noTerm")}</h2>
            <SortableCourses courses={g.items} onOrder={(ids) => saveOrder(g.term, ids)} onMenu={openMenu} />
          </section>
        ))
      )}
      {/* Overlays live on <body>: the page's entrance animation (a transform) would otherwise
          make "position: fixed" relative to the page instead of the window. */}
      {createPortal(
        <>
          <button className="history-fab button" type="button" onClick={() => setHistoryOpen(true)}>
            {t("courses.history")}
          </button>
          {historyOpen && <HistoryPanel onClose={closeHistory} onMenu={openMenu} onChanged={reload} />}
          {menu && (
            <CourseMenu
              course={menu.course}
              x={menu.x}
              y={menu.y}
              onClose={closeMenu}
              onDone={(n) => {
                setNote(n);
                reload();
              }}
            />
          )}
        </>,
        document.body,
      )}
    </div>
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
      <div className="card-row">
        <h1>{lib.data.course.code}</h1>
        {/* The shell opens linja://window/... as a window of its own; a browser opens a tab. */}
        <a
          className="button button-primary"
          href={inShell() ? `linja://window/courses/${id}` : `#/study/${id}`}
          target={inShell() ? undefined : "_blank"}
          rel="noreferrer"
        >
          {t("course.openWindow")}
        </a>
      </div>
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
      <p className="muted small">{t("library.policy")}</p>
      <div className="card-row">
        <input
          className="input search"
          type="search"
          placeholder={t("library.search")}
          aria-label={t("library.search")}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <OpenFolder kind="course" id={lib.course.id} area="library" label={t("library.openAll")} />
      </div>
      {lib.categories.map((cat) => {
        const group = files.filter((f) => f.category === cat.id);
        if (group.length === 0) return null;
        const missing = group.filter(canDownload).length;
        return (
          <section key={cat.id} className={`stack stack-tight shelf shelf-${cat.id}`}>
            <div className="card-row">
              <h2>
                {cat.name} <span className="count-pill">{group.length}</span>
              </h2>
              <span className="card-row">
                {missing > 0 && (
                  <BulkDownload courseId={lib.course.id} category={cat.id} count={missing} />
                )}
                <OpenFolder kind="course" id={lib.course.id} area={cat.id} />
              </span>
            </div>
            {cat.id === "labs" || (cat.id === "other" && group.some((f) => f.location && !f.location.includes("·"))) ? (
              <LabFolders courseId={lib.course.id} category={cat.id} files={group} />
            ) : (
              <div className="group">
                {group.map((f) => (
                  <div key={f.id} className="row">
                    <div className="row-main">
                      {f.downloaded ? (
                        <button type="button" className="file-link" onClick={() => openFile(f.title, { kind: "library", id: f.id })}>
                          {f.title}
                        </button>
                      ) : (
                        <span className="muted">{f.title}</span>
                      )}
                      <span className="row-meta">
                        {[f.kind === "announcement" ? t("library.announcement") : f.location, localTime(f.updated_at),
                          f.version > 1 ? t("library.version", { n: f.version }) : ""]
                          .filter(Boolean)
                          .join(" · ")}
                        {!f.downloaded && f.skipped_reason && ` · ${t(`library.skipped.${f.skipped_reason}`)}`}
                        {f.canvas_url && (
                          <>
                            {" · "}
                            <a href={f.canvas_url} target="_blank" rel="noreferrer">
                              {t("library.onCanvas")}
                            </a>
                          </>
                        )}
                      </span>
                      {open === f.id && <PdfViewer id={f.id} />}
                    </div>
                    <span className="row-end">
                      {f.viewable ? (
                        <button className="button button-primary" type="button" onClick={() => setOpen(open === f.id ? null : f.id)}>
                          {open === f.id ? t("library.close") : t("library.read")}
                        </button>
                      ) : f.downloaded ? (
                        <OpenFolder kind="library" id={f.id} label={t("library.reveal")} />
                      ) : canDownload(f) ? (
                        <DownloadOne id={f.id} />
                      ) : null}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </section>
        );
      })}
    </div>
  );
}

function canDownload(f: Library["files"][number]): boolean {
  return !f.downloaded && (f.kind === "file" || f.kind === "assignment_file") && f.skipped_reason !== "locked";
}

/** One file straight into its folder, then shown in the file manager. */
function DownloadOne({ id }: { id: number }) {
  const [state, setState] = useState<"idle" | "busy" | "failed">("idle");
  const go = () => {
    setState("busy");
    api
      .libraryDownload(id)
      .then(() => api.openFolder("library", id).catch(() => undefined))
      .then(() => setState("idle"))
      .catch(() => setState("failed"));
  };
  return (
    <button className={`button button-folder is-${state}`} type="button" disabled={state === "busy"} onClick={go}>
      <span className="folder-glyph" aria-hidden="true" />
      {state === "busy" ? t("library.downloading") : state === "failed" ? t("library.downloadFailed") : t("library.download")}
    </button>
  );
}

/** Every listed file of a category or lab folder, each into its place (no zip). */
function BulkDownload({ courseId, category, folder, count }: { courseId: number; category: string; folder?: string; count: number }) {
  const [state, setState] = useState<"idle" | "queued" | "failed">("idle");
  const go = () =>
    void api
      .libraryDownloadMany(courseId, category, folder)
      .then(() => setState("queued"))
      .catch(() => setState("failed"));
  return (
    <button className="button" type="button" disabled={state === "queued"} onClick={go}>
      {state === "queued"
        ? t("library.downloadingAll")
        : state === "failed"
          ? t("library.downloadFailed")
          : t(folder ? "library.downloadFolder" : "library.downloadAll", { n: count })}
    </button>
  );
}

/** Labs keep their Canvas folders: one card per folder, downloaded as a whole. */
function LabFolders({ courseId, category, files }: { courseId: number; category: string; files: Library["files"] }) {
  const folders = new Map<string, Library["files"]>();
  for (const f of files) {
    const key = f.location.split("/")[0] || t("library.looseFiles");
    folders.set(key, [...(folders.get(key) ?? []), f]);
  }
  return (
    <div className="lab-grid">
      {[...folders.entries()].map(([name, group]) => {
        const missing = group.filter(canDownload).length;
        const local = group.find((f) => f.downloaded);
        return (
          <div key={name} className="card lab-card">
            <span className="folder-big" aria-hidden="true" />
            <strong>{name}</strong>
            <span className="muted small">
              {t("library.filesCount", { n: group.length })}
              {missing > 0 && ` · ${t("library.notDownloaded", { n: missing })}`}
            </span>
            <span className="muted small lab-names">{group.slice(0, 4).map((f) => f.title).join(" · ")}</span>
            <span className="card-row">
              {missing > 0 && <BulkDownload courseId={courseId} category={category} folder={name} count={missing} />}
              {local && <OpenFolder kind="library" id={local.id} />}
            </span>
          </div>
        );
      })}
    </div>
  );
}

export function PdfViewer({ id }: { id: number }) {
  const [url, setUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let current: string | null = null;
    api
      .slidePdf(id)
      .then((u) => {
        current = u;
        setUrl(u);
      })
      .catch(() => setFailed(true));
    return () => {
      if (current) URL.revokeObjectURL(current);
    };
  }, [id]);
  if (failed) return <p className="muted">{t("library.pdfFailed")}</p>;
  if (!url) return <p className="loading">{t("loading")}</p>;
  return <iframe className="pdf-frame" src={url} title={t("library.read")} />;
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
              <h2>
                {p.title}
                {p.origin === "external" && <span className="tag"> {t("practice.external")}</span>}
              </h2>
              <span className="importance small" aria-label={t("knowledge.importance", { n: p.importance })}>
                {"●".repeat(p.importance)}
                {"○".repeat(3 - p.importance)}
              </span>
              <Rich text={p.body} />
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
  const weekly = useData(() => api.weekly(id), [id]);
  const exams = useData(() => api.exams(id), [id]);
  const [error, setError] = useState<string | null>(null);
  const go = (body: Parameters<typeof api.startPractice>[0]) =>
    void api
      .startPractice(body)
      .then((p) => {
        window.location.hash = `#/practice/${p.id}`;
      })
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)));
  const next = (exams.data ?? []).find((e) => new Date(e.at).getTime() - Date.now() < 14 * 86_400_000);
  return (
    <div className="stack">
      {next && (
        <div className="card exam-card">
          <div className="card-row">
            <span>
              <strong>{next.title}</strong>
              <span className="muted"> · {t("exams.countdown", { days: Math.max(0, Math.ceil((new Date(next.at).getTime() - Date.now()) / 86_400_000)) })}</span>
            </span>
            <button className="button button-primary" type="button" onClick={() => go({ kind: "exam", course_id: id, count: 30 })}>
              {t("exams.review")}
            </button>
          </div>
          <p className="muted small">{t("exams.reviewHint")}</p>
        </div>
      )}
      <WeeklyCard packs={weekly.data ?? []} />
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
            {c.points[0]?.origin !== "external" && (
              <span className="row-end">
                <button className="button" type="button" onClick={() => go({ kind: "chapter", course_id: id, chapter: c.name, count: 15 })}>
                  {t("practice.startChapter")}
                </button>
              </span>
            )}
          </div>
        ))}
      </div>
      <ExamDates courseId={id} exams={exams.data ?? []} reload={exams.reload} />
      {error && <p role="status">{t("error.generic", { detail: error })}</p>}
    </div>
  );
}

/** This week's study pack (REQUIREMENTS §4.10 每周学习包); earlier weeks fold away. */
function WeeklyCard({ packs }: { packs: WeeklyPack[] }) {
  const [reading, setReading] = useState<number | null>(null);
  const [current, ...earlier] = packs;
  if (!current) return <p className="muted">{t("weekly.none")}</p>;
  const body = (p: WeeklyPack) => (
    <div className="stack stack-tight">
      <div className="card-row">
        <span>
          <strong>{p.label}</strong>
          <span className="muted"> · {t(`weekly.status.${p.status}`, { n: p.new_points })}</span>
        </span>
        <span className="card-row">
          {p.text && (
            <button className="button" type="button" onClick={() => setReading(reading === p.id ? null : p.id)}>
              {reading === p.id ? t("weekly.close") : t("weekly.read")}
            </button>
          )}
          {p.practice_id && (
            <a className="button button-primary" href={`#/practice/${p.practice_id}`}>
              {p.score === null ? t("weekly.test") : t("weekly.score", { score: Math.round(p.score) })}
            </a>
          )}
        </span>
      </div>
      {reading === p.id && <Rich className="article" text={p.text} />}
    </div>
  );
  return (
    <div className="stack stack-tight">
      <div className="card hero-card">{body(current)}</div>
      {earlier.length > 0 && (
        <details>
          <summary className="muted">{t("weekly.earlier", { n: earlier.length })}</summary>
          <div className="group">
            {earlier.map((p) => (
              <div key={p.id} className="row">
                {body(p)}
              </div>
            ))}
          </div>
        </details>
      )}
    </div>
  );
}

function ExamDates({ courseId, exams, reload }: { courseId: number; exams: Exam[]; reload: () => void }) {
  const [title, setTitle] = useState("");
  const [date, setDate] = useState("");
  const [note, setNote] = useState<string | null>(null);
  const fail = (e: unknown) => setNote(t("error.generic", { detail: e instanceof Error ? e.message : String(e) }));
  const add = () =>
    void api
      .addExam(courseId, title.trim(), date)
      .then(() => {
        setTitle("");
        setDate("");
        setNote(null);
        reload();
      })
      .catch(fail);
  return (
    <section className="stack stack-tight" aria-labelledby="exams">
      <h2 id="exams">{t("exams.title")}</h2>
      {exams.length === 0 ? (
        <p className="muted">{t("exams.none")}</p>
      ) : (
        <ul className="group">
          {exams.map((e) => (
            <li key={`${e.source}-${e.id ?? e.title}-${e.at}`} className="row">
              <div className="row-main">
                <span>{e.title}</span>
                <span className="row-meta">
                  {localDate(e.at)} · {t(`exams.source.${e.source}`)}
                </span>
              </div>
              {e.id !== null && (
                <span className="row-end">
                  <button className="button" type="button" onClick={() => void api.deleteExam(courseId, e.id as number).then(reload).catch(fail)}>
                    {t("exams.remove")}
                  </button>
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
      <div className="exam-add">
        <input className="input" placeholder={t("exams.name")} aria-label={t("exams.name")} value={title} onChange={(e) => setTitle(e.target.value)} />
        <input className="input" type="date" aria-label={t("exams.date")} value={date} onChange={(e) => setDate(e.target.value)} />
        <button className="button" type="button" disabled={!title.trim() || !date} onClick={add}>
          {t("exams.add")}
        </button>
      </div>
      {note && <p role="status">{note}</p>}
    </section>
  );
}

function MistakesTab({ id }: { id: number }) {
  const { data, error, authError } = useData(() => api.mistakes(id), [id]);
  if (!data) return <Feedback error={error} authError={authError} />;
  if (data.length === 0) return <p className="muted">{t("mistakes.empty")}</p>;
  const real = data.filter((q) => q.cause !== "careless");
  const slips = data.filter((q) => q.cause === "careless");
  const byPoint = new Map<string, Question[]>();
  for (const q of real) byPoint.set(q.point, [...(byPoint.get(q.point) ?? []), q]);
  return (
    <div className="stack">
      {[...byPoint.entries()].map(([point, qs]) => (
        <section key={point} className="stack stack-tight">
          <h2>{point}</h2>
          <ul className="group">
            {qs.map((q) => (
              <li key={q.id} className="row">
                <div className="row-main stack stack-tight">
                  <Rich text={q.stem} />
                  {q.analysis && (
                    <div className="analysis">
                      <span className="muted small">{t("practice.analysis")}</span>
                      <Rich text={q.analysis} />
                    </div>
                  )}
                  <span className="row-meta">
                    <RichInline text={t("mistakes.answer", { answer: asMath(q.answer ?? "") })} /> · {t("mistakes.due", { due: localTime(q.review_due) })}
                  </span>
                </div>
              </li>
            ))}
          </ul>
        </section>
      ))}
      {slips.length > 0 && (
        <section className="stack stack-tight">
          <h2>{t("mistakes.careless")}</h2>
          <p className="muted small">{t("mistakes.carelessHint")}</p>
          <ul className="group">
            {slips.map((q) => (
              <li key={q.id} className="row">
                <div className="row-main">
                  <Rich text={q.stem} />
                  <span className="row-meta">{t("mistakes.due", { due: localTime(q.review_due) })}</span>
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

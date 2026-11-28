import { useEffect, useMemo, useRef, useState } from "react";
import { api, type Depth, type LessonCut, type Question, type SelfCourse, type SkipReason, type StudyChapter, type StudyFile, type Unit } from "../api";
import { localTime, t } from "../i18n";
import { useData } from "../useData";
import { openCourseWindow } from "./CourseList";
import { OpenFolder } from "./OpenFolder";
import { Rich } from "./Rich";

/* Courses of one's own (REQUIREMENTS §4.15, DESIGN 自学课程与跳过): making one, its folder and
 * plan, a lesson's brief, and skipping a knowledge point (§4.10.2). All decisions are the
 * backend's; these only show them and pass the student's words on. */

const errorText = (e: unknown) => t("error.generic", { detail: e instanceof Error ? e.message : String(e) });

/** "想学什么？": the words go to Main first (a course, collecting, ...); a plain name makes a course. */
export function NewCourse({ onMade }: { onMade?: (id: number) => void }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const done = (id: number) => {
    setText("");
    if (onMade) onMade(id);
    else openCourseWindow(id);
  };
  const submit = async () => {
    const words = text.trim();
    if (!words || busy) return;
    setBusy(true);
    setNote(null);
    try {
      const said = await api.say(words).catch(() => null);
      if (said?.reply) {
        setNote(said.reply);
        return;
      }
      if (said?.course_id) {
        done(said.course_id);
        return;
      }
      // Main did not make a course of it (no model, or it read the words otherwise): a course by that name.
      if (said?.unavailable) setNote(said.unavailable);
      const made = await api.selfCourseNew(words.slice(0, 80));
      await api.selfPlan(made.id, words).catch(() => undefined);
      done(made.id);
    } catch (e) {
      setNote(errorText(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="card new-course stack stack-tight" aria-labelledby="new-course">
      <h2 id="new-course">{t("self.new.title")}</h2>
      <form
        className="chat-form"
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <input
          className="input"
          value={text}
          maxLength={500}
          placeholder={t("self.new.placeholder")}
          aria-label={t("self.new.title")}
          onChange={(e) => setText(e.target.value)}
          disabled={busy}
        />
        <button className="button button-primary" type="submit" disabled={busy || !text.trim()}>
          {busy ? t("self.new.making") : t("self.new.make")}
        </button>
      </form>
      <span className="muted small">{t("self.new.hint")}</span>
      {note && (
        <p className="small" role="status">
          {note}
        </p>
      )}
    </section>
  );
}

/** How far the AI has read a scan, why it stopped, and "read again" (REQUIREMENTS §4.15 资料的读取). */
function FileReading({ file, scanning, onAgain }: { file: SelfCourse["files"][number]; scanning: boolean; onAgain: () => void }) {
  const r = file.reading;
  const again = (label: string) => (
    <button className="button" type="button" disabled={scanning} onClick={onAgain}>
      {label}
    </button>
  );
  if (!r) {
    if (!file.unreadable) return null;
    return (
      <span className="file-reading">
        <span className="muted small">{scanning ? t("self.read.waiting") : t("self.folder.unreadable")}</span>
        {!scanning && again(t("self.read.start"))}
      </span>
    );
  }
  if (r.stopped) {
    return (
      <span className="file-reading">
        <span className="attention small">{t(`self.read.stopped.${r.stopped}`, { done: r.done, total: r.total, failed: r.failed })}</span>
        {r.stopped !== "password" && r.stopped !== "damaged" && again(t("self.read.again"))}
      </span>
    );
  }
  if (!r.finished) {
    return (
      <span className="file-reading">
        <progress className="read-progress" max={Math.max(1, r.total)} value={r.done} aria-label={file.title} />
        <span className="muted small" role="status">
          {scanning ? t("self.read.progress", { done: r.done, total: r.total }) : t("self.read.paused", { done: r.done, total: r.total })}
        </span>
      </span>
    );
  }
  return (
    <span className="file-reading">
      <span className="muted small" title={t("self.read.cached")}>
        {r.later ? t("self.read.later", { done: r.done, total: r.total, later: r.later }) : t("self.read.done", { done: r.done, total: r.total })}
      </span>
      {again(t("self.read.again"))}
    </span>
  );
}

/** How the lessons were cut, so a strange cut can be seen and questioned (REQUIREMENTS §4.15 拆成一节一节的课). */
function LessonCutNote({ how }: { how: LessonCut }) {
  const waiting = how.waiting ?? [];
  if (how.lessons === 0) {
    return (
      <div className="stack stack-tight">
        {waiting.length === 0 && <p className="muted small">{t("self.how.nothing")}</p>}
        {waiting.map((w) => (
          <p key={w.title} className="muted small">{t("self.how.waiting", { title: w.title, pages: w.pages })}</p>
        ))}
      </div>
    );
  }
  const kind = (k: string) => t(`self.how.kind.${k}`);
  return (
    <details className="lesson-cut">
      <summary className="muted small">
        {t("self.how.title")}: {t("self.how.summary", { n: how.lessons, hours: Math.round((how.minutes ?? 0) / 6) / 10, stages: Math.max(1, how.stages ?? 1) })}
      </summary>
      <div className="stack stack-tight">
        <p className="muted small">{t(how.by === "coach" ? "self.how.by.coach" : "self.how.by.cut")}</p>
        {(how.condensed ?? 0) > 0 && (
          <p className="muted small">{t("self.how.condensed", { most: how.most ?? 0, hours: Math.round((how.condensed ?? 0) / 6) / 10 })}</p>
        )}
        {how.weights && (how.weights.core > 0 || how.weights.minor > 0) && (
          <p className="muted small">
            {t("self.how.weights", { core: how.weights.core, minor: how.weights.minor })}
            {how.weights.minor > 0 && ` ${t("self.how.optional")}`}
          </p>
        )}
        {(how.files ?? []).filter((f) => f.pages > 0).map((f) => (
          <p key={f.title} className="muted small">
            {t(`self.how.source.${f.source}`, { title: f.title, kind: kind(f.kind), n: f.entries })}
          </p>
        ))}
        {(how.skipped ?? []).map((s) => (
          <p key={`${s.title}-${s.from}`} className="muted small">
            {t("self.how.skipped", { title: s.title, from: s.from, to: s.to, why: s.why })}
          </p>
        ))}
        {waiting.map((w) => (
          <p key={w.title} className={w.whole ? "muted small" : "attention small"}>
            {t(w.whole ? "self.how.whole" : "self.how.waiting", { title: w.title, pages: w.pages })}
          </p>
        ))}
        {(how.problems ?? []).length > 0 && (
          <details>
            <summary className="muted small">{t("self.how.problems", { n: (how.problems ?? []).length })}</summary>
            <ul className="muted small">
              {(how.problems ?? []).map((p, i) => <li key={i}>{p}</li>)}
            </ul>
          </details>
        )}
      </div>
    </details>
  );
}

/** The course's folder, what was found and collected, what the student is asked to find, and the
 * conversation with the Coach about the plan. */
export function OwnCourse({ courseId, onLessons }: { courseId: number; onLessons: () => void }) {
  const { data, reload } = useData(() => api.selfCourse(courseId), [courseId]);
  const [note, setNote] = useState<string | null>(null);
  const lessons = useRef(-1);
  const busy = (data?.busy.length ?? 0) > 0 || Boolean(data?.plan.waiting);
  // While something is being done for the course, look again now and then.
  useEffect(() => {
    // A reply is awaited only after the student spoke (the Coach's opening asks, but waits for nobody).
    const awaiting = data?.plan.status === "asking" && data.plan.talk.at(-1)?.who === "user";
    if (!busy && !awaiting) return undefined;
    const timer = window.setInterval(reload, 2500);
    return () => window.clearInterval(timer);
  }, [busy, data?.plan.status, data?.plan.talk, reload]);
  useEffect(() => {
    if (!data) return;
    if (lessons.current >= 0 && data.lessons.count !== lessons.current) onLessons();
    lessons.current = data.lessons.count;
  }, [data, onLessons]);
  if (!data) return null;
  const run = (p: Promise<unknown>) =>
    void p.then(() => {
      setNote(null);
      reload();
    }, (e: unknown) => setNote(errorText(e)));
  const mats = data.files.filter((f) => f.where === "materials" && !f.removed);
  const got = data.files.filter((f) => f.where === "collected" && !f.removed);
  return (
    <div className="own-course">
      <PlanTalk course={data} onSaid={reload} />
      <div className="stack own-material">
        <section className="card stack stack-tight">
          <div className="card-row">
            <h2>{t("self.folder.title")}</h2>
            <span className="card-row">
              <OpenFolder kind="course" id={courseId} area="materials" label={t("self.folder.open")} />
              <button className="button" type="button" disabled={data.busy.includes("refresh")} onClick={() => run(api.selfScan(courseId))}>
                {data.busy.includes("refresh") ? t("self.folder.working") : t("self.folder.scan")}
              </button>
            </span>
          </div>
          <p className="muted small">{t("self.folder.hint", { path: data.folders.materials })}</p>
          {mats.length === 0 ? (
            <p className="muted">{t("self.folder.empty")}</p>
          ) : (
            <ul className="own-files">
              {mats.map((f) => (
                <li key={f.id} className={f.unreadable && !f.reading?.finished ? "is-unreadable" : ""}>
                  <span>{f.location ? `${f.location}/` : ""}{f.title}</span>
                  <FileReading file={f} scanning={data.busy.includes("scan")} onAgain={() => run(api.selfReread(courseId, f.id))} />
                </li>
              ))}
            </ul>
          )}
          <p className="muted small">
            {t("self.lessons.count", { n: data.lessons.count, done: data.lessons.done })}
            {data.scanned_at ? ` · ${t("self.folder.scanned", { at: localTime(data.scanned_at) })}` : ""}
          </p>
          {data.lessons.how && <LessonCutNote how={data.lessons.how} />}
          {data.lessons.count > 0 && (
            <div className="card-row">
              <button className="button" type="button" onClick={() => run(api.selfReplan(courseId))} title={t("self.lessons.replanHint")}>
                {t("self.lessons.replan")}
              </button>
              <OpenFolder kind="course" id={courseId} area="view" label={t("self.lessons.view")} />
            </div>
          )}
        </section>
        <StudyIndex course={data} onChanged={reload} />
        <Collect course={data} onStarted={reload} />
        {data.asked.length > 0 && (
          <section className="card stack stack-tight">
            <h2>{t("self.asked.title")}</h2>
            <ul className="own-files">
              {data.asked.map((a) => (
                <li key={a.id} className={a.done ? "is-done" : ""}>
                  <span>{a.body}</span>
                  <span className="muted small">{a.done ? t("self.asked.found") : t("self.asked.open")}</span>
                </li>
              ))}
            </ul>
          </section>
        )}
        {got.length > 0 && <p className="muted small">{t("self.collect.saved", { n: got.length })}</p>}
        {note && (
          <p role="status" className="small">
            {note}
          </p>
        )}
      </div>
    </div>
  );
}

function PlanTalk({ course, onSaid }: { course: SelfCourse; onSaid: () => void }) {
  const [text, setText] = useState("");
  const [note, setNote] = useState<string | null>(null);
  const waiting = course.busy.includes("plan");
  const plan = course.plan.plan;
  const send = (words: string) => {
    if (!words.trim() || waiting) return;
    setText("");
    setNote(null);
    void api.selfPlan(course.id, words).then(onSaid, (e: unknown) => setNote(errorText(e)));
  };
  return (
    <section className="card stack own-plan" aria-labelledby="own-plan">
      <h2 id="own-plan">{t("self.plan.title")}</h2>
      <ol className="chat-lines" aria-live="polite">
        {course.plan.talk.length === 0 && <li className="muted">{t("self.plan.start", { name: course.name })}</li>}
        {course.plan.talk.map((x, i) => (
          <li key={i} className={`chat-line ${x.who === "user" ? "is-mine" : "is-pet"}`}>
            <span className="muted small">{x.who === "user" ? t("companion.talk.me") : x.who === "coach" ? t("role.coach") : t("self.plan.failed")}</span>
            {x.who === "error" ? <p className="pet-wrong">{x.text}</p> : <Rich text={x.text} />}
          </li>
        ))}
        {waiting && <li className="muted">{t("self.plan.thinking")}</li>}
      </ol>
      {course.plan.status === "planned" && plan.stages && plan.stages.length > 0 && (
        <div className="stack stack-tight">
          <strong>{plan.goal}</strong>
          <ol className="own-stages">
            {plan.stages.map((s, i) => (
              <li key={i}>
                <strong>{s.title}</strong> <span className="muted small">{s.covers}</span>
              </li>
            ))}
          </ol>
        </div>
      )}
      <form
        className="chat-form"
        onSubmit={(e) => {
          e.preventDefault();
          send(text);
        }}
      >
        <input className="input" value={text} maxLength={2000} placeholder={t("self.plan.placeholder")} aria-label={t("self.plan.placeholder")} onChange={(e) => setText(e.target.value)} disabled={waiting} />
        <button className="button button-primary" type="submit" disabled={waiting || !text.trim()}>
          {t("pet.chat.send")}
        </button>
        {course.plan.status === "asking" && (
          <button className="button" type="button" disabled={waiting} onClick={() => send(t("self.plan.enough"))}>
            {t("self.plan.enoughButton")}
          </button>
        )}
      </form>
      {note && <p role="status" className="small">{note}</p>}
    </section>
  );
}

function Collect({ course, onStarted }: { course: SelfCourse; onStarted: () => void }) {
  const [topic, setTopic] = useState("");
  const [note, setNote] = useState<string | null>(null);
  const working = course.busy.includes("collect");
  const failed = course.collected.filter((c) => c.status === "failed");
  return (
    <section className="card stack stack-tight">
      <h2>{t("self.collect.title")}</h2>
      <p className="muted small">{t("self.collect.hint")}</p>
      <form
        className="chat-form"
        onSubmit={(e) => {
          e.preventDefault();
          if (!topic.trim()) return;
          void api.selfCollect(course.id, topic.trim()).then(
            () => {
              setTopic("");
              setNote(null);
              onStarted();
            },
            (err: unknown) => setNote(errorText(err)),
          );
        }}
      >
        <input className="input" value={topic} maxLength={500} placeholder={t("self.collect.placeholder")} aria-label={t("self.collect.title")} onChange={(e) => setTopic(e.target.value)} disabled={working} />
        <button className="button" type="submit" disabled={working || !topic.trim()}>
          {working ? t("self.collect.working") : t("self.collect.start")}
        </button>
      </form>
      {course.collected.length > 0 && (
        <p className="muted small">
          {t("self.collect.result", { saved: course.collected.filter((c) => c.status === "saved").length, failed: failed.length })}
        </p>
      )}
      {failed.length > 0 && (
        <details>
          <summary className="small">{t("self.collect.failed")}</summary>
          <ul className="own-files">
            {failed.map((c) => (
              <li key={c.id}>
                <span className="small">{c.title || c.url}</span>
                <span className="muted small">{c.reason}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
      {note && <p role="status" className="small">{note}</p>}
    </section>
  );
}

/** Above a lesson's material: how long, what for, the brief, and "学完了". */
export function LessonHead({ unit, onDone }: { unit: Unit; onDone: () => void }) {
  const [open, setOpen] = useState(!unit.done);
  const { data, reload } = useData(() => (open ? api.unitBrief(unit.id) : Promise.resolve(null)), [unit.id, open]);
  useEffect(() => {
    if (!data?.writing) return undefined;
    const timer = window.setInterval(reload, 3000);
    return () => window.clearInterval(timer);
  }, [data?.writing, reload]);
  return (
    <section className="lesson-head" aria-label={t("self.lesson.label")}>
      <div className="card-row">
        <span className="small">
          {unit.stage_title ? `${unit.stage_title} · ` : ""}
          {unit.minutes ? t("self.lesson.minutes", { n: unit.minutes }) : ""}
        </span>
        <span className="card-row">
          <button className="link-button small" type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
            {open ? t("self.lesson.hideBrief") : t("self.lesson.showBrief")}
          </button>
          <button className={`button${unit.done ? "" : " button-primary"}`} type="button" aria-pressed={Boolean(unit.done)} onClick={() => void api.unitDone(unit.id, !unit.done).then(onDone)}>
            {unit.done ? t("self.lesson.undone") : t("self.lesson.done")}
          </button>
        </span>
      </div>
      {open && (
        <div className="lesson-brief">
          {unit.goals && unit.goals.length > 0 && (
            <ul className="small">
              {unit.goals.map((g, i) => (
                <li key={i}>{g}</li>
              ))}
            </ul>
          )}
          {data?.brief ? (
            <Rich text={data.brief} />
          ) : (
            <p className="muted small">{data?.reading ? t("self.lesson.reading", { n: data.reading }) : data?.writing ? t("self.lesson.writing") : ""}</p>
          )}
        </div>
      )}
    </section>
  );
}

/** "跳过这个知识点": a small button, a reason, and undo (REQUIREMENTS §4.10.2). */
export function SkipPoint({ pointId, skipped, onChanged }: { pointId: number; skipped: boolean; onChanged: () => void }) {
  const [open, setOpen] = useState(false);
  if (skipped)
    return (
      <span className="card-row small">
        <span className="tag">{t("skip.done")}</span>
        <button className="link-button small" type="button" onClick={() => void api.restorePoint(pointId).then(onChanged)}>
          {t("skip.undo")}
        </button>
      </span>
    );
  return open ? (
    <span className="skip-pick" role="group" aria-label={t("skip.why")}>
      {(["known", "unimportant", "outdated"] as SkipReason[]).map((r) => (
        <button
          key={r}
          className="link-button small"
          type="button"
          onClick={() =>
            void api.skipPoint(pointId, r).then(() => {
              setOpen(false);
              onChanged();
            })
          }
        >
          {t(`skip.reason.${r}`)}
        </button>
      ))}
      <button className="link-button small" type="button" onClick={() => setOpen(false)}>
        {t("skip.cancel")}
      </button>
    </span>
  ) : (
    <button className="link-button small skip-button" type="button" title={t("skip.hint")} onClick={() => setOpen(true)}>
      {t("skip.button")}
    </button>
  );
}

export function skipOf(q: Question): { id: number; skipped: boolean } | null {
  return q.point_id ? { id: q.point_id, skipped: Boolean(q.skipped) } : null;
}

/** The library of skipped points for a course: search, and restore. */
export function SkippedPoints({ courseId }: { courseId: number }) {
  const [q, setQ] = useState("");
  const { data, reload } = useData(() => api.skips(courseId, q), [courseId, q]);
  return (
    <section className="stack stack-tight skipped" aria-labelledby={`skipped-${courseId}`}>
      <h3 id={`skipped-${courseId}`}>{t("skip.library")}</h3>
      <input className="input" type="search" value={q} placeholder={t("skip.search")} aria-label={t("skip.search")} onChange={(e) => setQ(e.target.value)} />
      {data && data.length === 0 && <p className="muted small">{q ? t("skip.noneFound") : t("skip.none")}</p>}
      <ul className="own-files">
        {(data ?? []).map((s) => (
          <li key={s.point}>
            <span>
              {s.title} <span className="muted small">· {t(`skip.reason.${s.reason}`)} · {localTime(s.at)}</span>
            </span>
            <button className="link-button small" type="button" onClick={() => void api.restorePoint(s.point).then(reload)}>
              {t("skip.restore")}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** 今天的课: the next lesson of each course in lessons. */
export function TodayLessons() {
  const { data } = useData(api.lessonsToday, []);
  if (!data || data.length === 0) return null;
  return (
    <section className="section" aria-labelledby="today-lessons">
      <h2 id="today-lessons">{t("self.today.title")}</h2>
      <div className="today-lessons">
        {data.map((c) => (
          <button key={c.course_id} type="button" className="card today-lesson" onClick={() => openCourseWindow(c.course_id)}>
            <span className="muted small">{c.course}</span>
            <strong>{c.next ? c.next.title : t("self.today.allDone")}</strong>
            <span className="small">
              {c.next?.minutes ? t("self.lesson.minutes", { n: c.next.minutes }) : ""}
              {c.next?.stage ? ` · ${c.next.stage}` : ""}
            </span>
            <span className="muted small">{t("self.lessons.count", { n: c.total, done: c.done })}</span>
          </button>
        ))}
      </div>
    </section>
  );
}

/** 资料目录: what the material holds, what of it is learned and how deep (REQUIREMENTS §4.15 先有索引、
 * 学什么拆什么). Ticks and the conversation with the Coach change the same scope. */
function StudyIndex({ course, onChanged }: { course: SelfCourse; onChanged: () => void }) {
  const files = course.index ?? [];
  const key = (f: StudyFile, c: StudyChapter) => `${f.file_id}:${c.from}`;
  const shown = useMemo(() => {
    const out: Record<string, Depth | ""> = {};
    for (const f of files) for (const c of f.chapters) out[key(f, c)] = c.in_scope ? c.depth : "";
    return out;
  }, [files]);
  const [picked, setPicked] = useState<Record<string, Depth | "">>({});
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    setPicked(shown);
  }, [shown]);
  if (files.length === 0) return null;
  const changed = Object.keys(shown).some((k) => (picked[k] ?? "") !== shown[k]);
  const busy = course.busy.includes("scope");
  const apply = () => {
    const parts = files.flatMap((f) =>
      f.chapters.filter((c) => picked[key(f, c)]).map((c) => ({ file_id: f.file_id, from: c.from, to: c.to, depth: picked[key(f, c)] as Depth })),
    );
    void api.selfScope(course.id, parts).then(
      (r) => {
        setProblem(r.problems.length ? r.problems.join("; ") : null);
        onChanged();
      },
      (e: unknown) => setProblem(errorText(e)),
    );
  };
  const study = course.study;
  const asked = study
    ? [
        study.lesson_minutes ? t("self.index.study.minutes", { n: study.lesson_minutes }) : "",
        study.max_lessons ? t("self.index.study.max", { n: study.max_lessons }) : "",
        study.questions_per_lesson ? t("self.index.study.questions", { n: study.questions_per_lesson }) : "",
        study.notes,
      ].filter(Boolean)
    : [];
  return (
    <section className="card stack stack-tight study-index" aria-labelledby={`study-index-${course.id}`}>
      <h2 id={`study-index-${course.id}`}>{t("self.index.title")}</h2>
      <p className="muted small">{t("self.index.hint")}</p>
      {files.map((f) => (
        <div key={f.file_id} className="stack stack-tight">
          <p className="small">{f.title}</p>
          <ul className="study-chapters">
            {f.chapters.map((c) => {
              const k = key(f, c);
              const depth = picked[k] ?? "";
              return (
                <li key={k} className={depth ? "is-picked" : ""}>
                  <label className="study-pick">
                    <input type="checkbox" checked={Boolean(depth)} onChange={(e) => setPicked({ ...picked, [k]: e.target.checked ? "normal" : "" })} />
                    <span>
                      <span>{c.title}</span>
                      <span className="muted small">
                        {" · "}
                        {c.from ? t("self.index.pages", { from: c.from, to: c.to }) : t("self.index.whole")}
                        {" · "}
                        {t("self.index.minutes", { n: c.minutes })}
                      </span>
                      {c.about && <span className="muted small study-about">{c.about}</span>}
                    </span>
                  </label>
                  {depth && (
                    <select className="study-depth" value={depth} aria-label={t("self.index.depthLabel")} onChange={(e) => setPicked({ ...picked, [k]: e.target.value as Depth })}>
                      {(["deep", "normal", "light"] as const).map((d) => (
                        <option key={d} value={d}>
                          {t(`self.index.depth.${d}`)}
                        </option>
                      ))}
                    </select>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      ))}
      {asked.length > 0 && <p className="muted small">{t("self.index.study", { items: asked.join(t("self.index.sep")) })}</p>}
      <div className="card-row">
        <span className="muted small">{t("self.index.talk")}</span>
        <button className="button button-primary" type="button" disabled={!changed || busy} onClick={apply}>
          {busy ? t("self.index.applying") : t("self.index.apply")}
        </button>
      </div>
      {problem && <p role="status" className="attention small">{problem}</p>}
    </section>
  );
}

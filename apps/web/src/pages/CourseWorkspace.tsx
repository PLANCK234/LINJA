import { useEffect, useMemo, useState } from "react";
import { api, type LibraryFile, type Slide, type Unit, type UnitPart, type UnitPartInput, type Units } from "../api";
import { Rich, RichInline } from "../components/Rich";
import { MistakeCard } from "../components/MistakeCard";
import { LangSwitch } from "../components/LangSwitch";
import { FileView } from "../components/FileView";
import { OpenFolder } from "../components/OpenFolder";
import { Split } from "../components/Split";
import { inLang, lang, t, waiting } from "../i18n";
import { useData } from "../useData";
import { LibraryTab, PdfViewer, PracticeTab } from "./Courses";
import { CoachChat } from "./CourseStudy";
import { Feedback } from "./Feedback";
import { PracticePage } from "./Practice";
import { LessonHead, OwnCourse, SkippedPoints, SkipPoint } from "../components/SelfCourse";

/* The course workspace (REQUIREMENTS §4.10.0, DESIGN 课程工作台, owner 2026-11-23): the one
 * window of a course. No back link and no app navigation: everything about studying this
 * course happens here, organised by learning units that Main proposes and the student edits. */

const VIEWS = ["learn", "own", "library", "plan", "exams"] as const;
type View = (typeof VIEWS)[number];
const SIDE = ["coach", "points", "practice", "mistakes"] as const;
type Side = (typeof SIDE)[number];

function remember<T extends string>(key: string, fallback: T, allowed: readonly T[]): T {
  try {
    const v = window.localStorage.getItem(key) as T | null;
    return v && allowed.includes(v) ? v : fallback;
  } catch {
    return fallback;
  }
}
function store(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // A per-viewer convenience only.
  }
}

export function CourseWorkspacePage({ id }: { id: number }) {
  const lib = useData(() => api.library(id), [id]);
  const units = useData(() => api.courseUnits(id), [id]);
  const labs = useData(() => api.courseLabs(id), [id]);
  const [view, setView] = useState<View>(() => remember(`linja.ws.${id}.view`, "learn", VIEWS));
  const [unitId, setUnitId] = useState<number | null>(() => {
    const v = Number(remember(`linja.ws.${id}.unit`, "", [] as string[]) || NaN);
    return Number.isFinite(v) ? v : null;
  });
  const [data, setData] = useState<Units | null>(null);
  // Practice runs inside the workspace, in the middle column, wherever it was started.
  const [practiceId, setPracticeId] = useState<number | null>(null);
  const [opened, setOpened] = useState<LibraryFile | null>(null);
  useEffect(() => {
    setData(units.data);
  }, [units.data]);
  useEffect(() => {
    store(`linja.ws.${id}.view`, view);
  }, [id, view]);
  useEffect(() => {
    if (unitId !== null) store(`linja.ws.${id}.unit`, String(unitId));
  }, [id, unitId]);

  const course = lib.data?.course;
  const own = course?.source === "self";
  useEffect(() => {
    if (course) document.title = `${course.code} · LINJA`;
  }, [course]);
  // A new course of one's own opens on its folder and plan until it has lessons.
  const firstLook = useMemo(() => ({ done: false }), [id]);
  useEffect(() => {
    if (!own || !data || firstLook.done) return;
    firstLook.done = true;
    if (data.units.length === 0) setView("own");
  }, [own, data, firstLook]);

  const list = data?.units ?? [];
  const unit = list.find((u) => u.id === unitId) ?? list[0] ?? null;

  if (!lib.data || !data) return <Feedback error={lib.error ?? units.error} authError={lib.authError || units.authError} />;
  return (
    <div className="ws">
      <header className="ws-top">
        <div className="ws-title">
          <strong>{lib.data.course.code}</strong>
          <span className="muted small">{lib.data.course.name}</span>
          <LangSwitch />
          <SubjectPick courseId={id} />
          <Organize courseId={id} onDone={() => { units.reload(); lib.reload(); labs.reload(); }} />
        </div>
        <div className="segmented" role="tablist" aria-label={t("ws.views")}>
          {VIEWS.filter((v) => v !== "own" || own).map((v) => (
            <button key={v} type="button" role="tab" aria-selected={view === v} onClick={() => setView(v)}>
              {t(`ws.view.${v}`)}
            </button>
          ))}
        </div>
      </header>
      {view === "learn" && (
        <Learn
          courseId={id}
          data={data}
          files={lib.data.files}
          unit={unit}
          practiceId={practiceId}
          onPractice={setPracticeId}
          onPick={setUnitId}
          onChange={(next) => {
            setData(next);
            if (next.created) setUnitId(next.created);
          }}
          onLesson={() => units.reload()}
        />
      )}
      {view === "own" && own && (
        <div className="ws-page">
          <OwnCourse courseId={id} onLessons={() => { units.reload(); lib.reload(); }} />
        </div>
      )}
      {view === "library" && (
        <Split
          storeKey="linja.ws.split.library"
          defaults={{ left: 520 }}
          min={260}
          className="ws-library"
          left={
            <div className="ws-library-list">
              <LibraryTab lib={lib.data} onChanged={() => lib.reload()} onOpen={setOpened} selected={opened?.id ?? null} labs={labs.data ?? []} />
            </div>
          }
          middle={
            <section className="ws-library-view" aria-label={t("ws.preview")}>
              {opened ? (
                <>
                  <div className="viewer-bar">
                    <strong className="small">{opened.title}</strong>
                    <OpenFolder kind="library" id={opened.id} />
                  </div>
                  <FileView src={{ kind: "library", id: opened.id }} name={opened.ext ? `${opened.title}.${opened.ext}` : opened.title} />
                </>
              ) : (
                <p className="muted ws-empty">{t("ws.pickFile")}</p>
              )}
            </section>
          }
        />
      )}
      {view === "plan" && (
        <div className="ws-page">
          <Plan courseId={id} data={data} onOpen={(u) => { setUnitId(u); setView("learn"); }} />
        </div>
      )}
      {view === "exams" && (
        <div className="ws-page">
          <PracticeTab
            id={id}
            onStart={(pid) => {
              setPracticeId(pid);
              setView("learn");
            }}
          />
        </div>
      )}
    </div>
  );
}

/* ---------------------------------------------------------------- learn: three columns */

function Learn({
  courseId,
  data,
  files,
  unit,
  practiceId,
  onPractice,
  onPick,
  onChange,
  onLesson,
}: {
  courseId: number;
  data: Units;
  files: LibraryFile[];
  unit: Unit | null;
  practiceId: number | null;
  onPractice: (id: number | null) => void;
  onPick: (id: number) => void;
  onChange: (u: Units) => void;
  onLesson: () => void;
}) {
  const [part, setPart] = useState(0);
  const [extra, setExtra] = useState<Slide | null>(null); // a file the Coach opened
  const [side, setSide] = useState<Side>(() => remember(`linja.ws.side`, "coach", SIDE));
  useEffect(() => {
    store("linja.ws.side", side);
  }, [side]);
  // The unit list folds away (owner, 2026-11-28), and practice runs beside the material by default,
  // in the right column, or wide in the middle when the student moves it there.
  const [folded, setFolded] = useState(() => remember("linja.ws.unitsFolded", "open", ["open", "folded"] as const) === "folded");
  const [where, setWhere] = useState(() => remember("linja.ws.practiceWhere", "side", ["side", "middle"] as const));
  const fold = (value: boolean) => {
    setFolded(value);
    store("linja.ws.unitsFolded", value ? "folded" : "open");
  };
  const place = (value: "side" | "middle") => {
    setWhere(value);
    store("linja.ws.practiceWhere", value);
  };
  const start = (pid: number | null) => {
    onPractice(pid);
    if (pid !== null) setSide("practice");
  };
  const sheet = (here: "side" | "middle") =>
    practiceId !== null && where === here ? (
      <div className={here === "middle" ? "ws-practice" : "ws-practice-side"}>
        <div className="card-row ws-practice-place">
          <button className="link-button small" type="button" onClick={() => place(here === "side" ? "middle" : "side")}>
            {t(here === "side" ? "ws.practiceWide" : "ws.practiceBeside")}
          </button>
        </div>
        <PracticePage id={practiceId} onLeave={() => onPractice(null)} leaveLabel={t(here === "side" ? "ws.practiceClose" : "ws.backToMaterial")} />
      </div>
    ) : null;
  useEffect(() => {
    setPart(0);
    setExtra(null);
  }, [unit?.id]);

  const current: UnitPart | null = unit?.parts[Math.min(part, (unit?.parts.length ?? 1) - 1)] ?? null;
  const activeSlide: Slide | null = extra ?? (current ? { id: current.file_id, title: current.title } : null);

  return (
    <Split
      storeKey="linja.ws.split.learn"
      defaults={{ left: 248, right: 400 }}
      className="ws-learn"
      folded={folded}
      onUnfold={() => fold(false)}
      unfoldLabel={t("ws.unfoldUnits")}
      left={
        <UnitList
          courseId={courseId}
          data={data}
          files={files}
          onFold={() => fold(true)}
          selected={unit?.id ?? null}
          onPick={(id) => {
            onPractice(null);
            onPick(id);
          }}
          onChange={onChange}
        />
      }
      middle={
      <section className="ws-center" aria-label={t("ws.material")}>
        {practiceId !== null && where === "middle" ? (
          sheet("middle")
        ) : !unit ? (
          <p className="muted ws-empty">{t("ws.noUnits")}</p>
        ) : (
          <>
            {unit.lesson && <LessonHead unit={unit} onDone={onLesson} />}
            <div className="viewer-tabs" role="tablist">
              {unit.parts.map((p, i) => (
                <button
                  key={`${p.file_id}-${p.page_from ?? 0}`}
                  type="button"
                  role="tab"
                  aria-selected={!extra && i === part}
                  className={`viewer-tab viewer-tab-title${!extra && i === part ? " is-active" : ""}`}
                  title={p.title}
                  onClick={() => {
                    setExtra(null);
                    setPart(i);
                  }}
                >
                  <span className="file-dot file-pdf" aria-hidden="true" />
                  {p.title}
                  {p.page_from !== null && <span className="muted small"> {t("ws.pages", { from: p.page_from, to: p.page_to ?? p.page_from })}</span>}
                </button>
              ))}
              {extra && (
                <button type="button" role="tab" aria-selected className="viewer-tab viewer-tab-title is-active" title={extra.title}>
                  <span className="file-dot file-pdf" aria-hidden="true" />
                  {extra.title}
                </button>
              )}
            </div>
            {extra ? (
              <PdfViewer key={`x${extra.id}`} id={extra.id} />
            ) : current ? (
              current.readable ? (
                <PdfViewer key={`${current.file_id}-${current.page_from ?? 1}`} id={current.file_id} page={current.page_from ?? 1} />
              ) : current.downloaded ? (
                // Notes, Word, code: shown as they are (a course of one's own is often not only PDFs).
                <div className="ws-fileview">
                  <FileView key={current.file_id} src={{ kind: "library", id: current.file_id }} name={current.title} />
                </div>
              ) : (
                <div className="ws-empty stack stack-tight">
                  <p className="muted">{t(current.downloaded ? "ws.notReadable" : "ws.notDownloaded", { name: current.title })}</p>
                  {current.downloaded && <OpenFolder kind="library" id={current.file_id} label={t("library.reveal")} />}
                </div>
              )
            ) : (
              <p className="muted ws-empty">{t("ws.unitEmpty")}</p>
            )}
          </>
        )}
      </section>
      }
      right={
      <aside className="ws-side" aria-label={t("ws.side")}>
        <div className="segmented ws-side-tabs" role="tablist">
          {SIDE.map((s) => (
            <button key={s} type="button" role="tab" aria-selected={side === s} onClick={() => setSide(s)}>
              {t(`ws.side.${s}`)}
            </button>
          ))}
        </div>
        <div className="ws-side-body">
          {side === "coach" && <CoachChat id={courseId} activeSlide={activeSlide} onOpen={(s) => setExtra(s)} />}
          {side === "points" && unit && <UnitPoints courseId={courseId} unitId={unit.id} />}
          {side === "practice" && unit && (practiceId === null || where === "middle") && (
            <UnitPractice courseId={courseId} unit={unit} onStart={start} />
          )}
          {side === "practice" && sheet("side")}
          {side === "mistakes" && unit && <UnitMistakes unitId={unit.id} />}
          {side !== "coach" && !unit && <p className="muted">{t("ws.noUnits")}</p>}
        </div>
      </aside>
      }
    />
  );
}

/* ---------------------------------------------------------------- the unit list */

function UnitList({
  courseId,
  data,
  files,
  selected,
  onFold,
  onPick,
  onChange,
}: {
  courseId: number;
  data: Units;
  files: LibraryFile[];
  onFold: () => void;
  selected: number | null;
  onPick: (id: number) => void;
  onChange: (u: Units) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const run = (p: Promise<Units>) =>
    void p.then((u) => {
      setNote(null);
      onChange(u);
    }).catch((e: unknown) => setNote(t("error.generic", { detail: e instanceof Error ? e.message : String(e) })));
  const units = data.units;
  const move = (i: number, step: number) => {
    const ids = units.map((u) => u.id);
    const j = i + step;
    if (j < 0 || j >= ids.length) return;
    [ids[i], ids[j]] = [ids[j] as number, ids[i] as number];
    run(api.orderUnits(courseId, ids));
  };
  const merge = (i: number) => {
    const a = units[i];
    const b = units[i + 1];
    if (!a || !b) return;
    run(api.setUnitParts(a.id, [...a.parts, ...b.parts].map(asInput)).then(() => api.deleteUnit(b.id)));
  };
  const placed = useMemo(() => new Set(units.flatMap((u) => u.parts.map((p) => p.file_id))), [units]);
  const loose = files.filter((f) => f.category === "slides" && !placed.has(f.id));

  return (
    <nav className="ws-units" aria-label={t("ws.units")}>
      <div className="card-row ws-units-head">
        <span className="card-row">
          <button className="fold-button" type="button" onClick={onFold} aria-label={t("ws.foldUnits")} title={t("ws.foldUnits")}>
            <span className="fold-triangle" aria-hidden="true" />
          </button>
          <strong>{t("ws.units")}</strong>
        </span>
        <button className="link-button small" type="button" aria-pressed={editing} onClick={() => setEditing(!editing)}>
          {editing ? t("ws.doneEditing") : t("ws.edit")}
        </button>
      </div>
      <ol className="ws-unit-list">
        {units.map((u, i) => (
          <li key={u.id}>
            {editing ? (
              <UnitEditor
                courseId={courseId}
                unit={u}
                index={i}
                count={units.length}
                others={units.filter((x) => x.id !== u.id)}
                onRun={run}
                onMove={(step) => move(i, step)}
                onMerge={() => merge(i)}
              />
            ) : (
              <button type="button" className="ws-unit" aria-current={u.id === selected} onClick={() => onPick(u.id)}>
                <span className={`ws-unit-no${u.done ? " is-done" : ""}`} aria-label={u.done ? t("self.lesson.isDone") : undefined}>
                  {u.done ? "✓" : i + 1}
                </span>
                <span className="ws-unit-main">
                  <span className="ws-unit-title">
                    {u.title}
                    {u.edited && <span className="ws-edited" title={t("ws.editedHint")} aria-label={t("ws.editedHint")} />}
                    {u.lesson && u.weight === "core" && (
                      <span className="tag ws-weight ws-weight-core" title={t("ws.weight.coreHint")}>{t("ws.weight.core")}</span>
                    )}
                    {u.lesson && u.weight === "minor" && (
                      <span className="tag ws-weight" title={t(u.chosen ? "ws.weight.chosenHint" : "ws.weight.minorHint")}>{t("ws.weight.minor")}</span>
                    )}
                  </span>
                  <span className="muted small">
                    {u.lesson
                      ? [u.stage_title ?? "", u.minutes ? t("self.lesson.minutes", { n: u.minutes }) : "", t("ws.unitPoints", { n: u.points })]
                          .filter(Boolean)
                          .join(" · ")
                      : t("ws.unitMeta", { files: u.parts.length, points: u.points })}
                    {u.due > 0 && ` · ${t("ws.unitDue", { n: u.due })}`}
                  </span>
                </span>
              </button>
            )}
          </li>
        ))}
      </ol>
      {data.other.points > 0 && <p className="muted small ws-other">{t("ws.other", { n: data.other.points })}</p>}
      <div className="stack stack-tight ws-units-foot">
        <button className="button" type="button" onClick={() => run(api.createUnit(courseId, ""))}>
          {t("ws.newUnit")}
        </button>
        {editing && (
          <>
            <button className="button" type="button" onClick={() => run(api.proposeUnits(courseId))} title={t("ws.proposeHint")}>
              {t("ws.propose")}
            </button>
            {loose.length > 0 && selected !== null && (
              <details className="ws-loose">
                <summary className="small">{t("ws.loose", { n: loose.length })}</summary>
                <ul>
                  {loose.map((f) => (
                    <li key={f.id} className="card-row">
                      <span className="small">{f.title}</span>
                      <button
                        className="link-button small"
                        type="button"
                        onClick={() => {
                          const target = units.find((u) => u.id === selected);
                          if (target) run(api.setUnitParts(target.id, [...target.parts.map(asInput), { file_id: f.id }]));
                        }}
                      >
                        {t("ws.addHere")}
                      </button>
                    </li>
                  ))}
                </ul>
              </details>
            )}
          </>
        )}
        {note && <p role="status" className="small">{note}</p>}
      </div>
    </nav>
  );
}

function asInput(p: UnitPart): UnitPartInput {
  return { file_id: p.file_id, page_from: p.page_from, page_to: p.page_to };
}

function UnitEditor({
  courseId,
  unit,
  index,
  count,
  others,
  onRun,
  onMove,
  onMerge,
}: {
  courseId: number;
  unit: Unit;
  index: number;
  count: number;
  others: Unit[];
  onRun: (p: Promise<Units>) => void;
  onMove: (step: number) => void;
  onMerge: () => void;
}) {
  const [title, setTitle] = useState(unit.title);
  useEffect(() => {
    setTitle(unit.title);
  }, [unit.title]);
  const parts = unit.parts.map(asInput);
  const setPart = (i: number, next: UnitPartInput | null) => {
    const list = next ? parts.map((p, j) => (j === i ? next : p)) : parts.filter((_, j) => j !== i);
    onRun(api.setUnitParts(unit.id, list));
  };
  const moveTo = (i: number, targetId: number) => {
    const target = others.find((u) => u.id === targetId);
    const p = parts[i];
    if (!target || !p) return;
    onRun(api.setUnitParts(target.id, [...target.parts.map(asInput), p]).then(() => api.setUnitParts(unit.id, parts.filter((_, j) => j !== i))));
  };
  return (
    <div className="ws-unit-edit stack stack-tight">
      <div className="card-row">
        <input
          className="input"
          aria-label={t("ws.unitName")}
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          onBlur={() => title.trim() && title !== unit.title && onRun(api.renameUnit(unit.id, title))}
          onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
        />
      </div>
      <div className="card-row ws-unit-actions">
        <button className="link-button small" type="button" disabled={index === 0} onClick={() => onMove(-1)}>
          {t("ws.up")}
        </button>
        <button className="link-button small" type="button" disabled={index === count - 1} onClick={() => onMove(1)}>
          {t("ws.down")}
        </button>
        <button className="link-button small" type="button" disabled={index === count - 1} onClick={onMerge}>
          {t("ws.mergeNext")}
        </button>
        <button className="link-button small" type="button" onClick={() => onRun(api.deleteUnit(unit.id))}>
          {t("ws.delete")}
        </button>
      </div>
      <ul className="ws-parts">
        {unit.parts.map((p, i) => (
          <PartEditor
            key={`${p.file_id}-${p.page_from ?? 0}-${i}`}
            part={p}
            others={others}
            onSave={(next) => setPart(i, next)}
            onRemove={() => setPart(i, null)}
            onMoveTo={(target) => moveTo(i, target)}
            onSplit={(at) => {
              if (p.page_from === null || p.page_to === null || at <= p.page_from || at > p.page_to) return;
              const head = { file_id: p.file_id, page_from: p.page_from, page_to: at - 1 };
              const tail = { file_id: p.file_id, page_from: at, page_to: p.page_to };
              onRun(
                api
                  .setUnitParts(unit.id, parts.map((x, j) => (j === i ? head : x)))
                  .then(() => api.createUnit(courseId, `${unit.title} (2)`))
                  .then((u) => (u.created ? api.setUnitParts(u.created, [tail]) : u)),
              );
            }}
          />
        ))}
      </ul>
    </div>
  );
}

function PartEditor({
  part,
  others,
  onSave,
  onRemove,
  onMoveTo,
  onSplit,
}: {
  part: UnitPart;
  others: Unit[];
  onSave: (p: UnitPartInput) => void;
  onRemove: () => void;
  onMoveTo: (unitId: number) => void;
  onSplit: (at: number) => void;
}) {
  const [from, setFrom] = useState(part.page_from?.toString() ?? "");
  const [to, setTo] = useState(part.page_to?.toString() ?? "");
  const [at, setAt] = useState("");
  const save = () => {
    const f = from.trim() ? Number(from) : null;
    const e = to.trim() ? Number(to) : null;
    if ((f === null) !== (e === null)) return; // both or neither
    if (f !== part.page_from || e !== part.page_to) onSave({ file_id: part.file_id, page_from: f, page_to: e });
  };
  return (
    <li className="ws-part stack stack-tight">
      <span className="small ws-part-title" title={part.title}>
        {part.title}
      </span>
      <span className="card-row small">
        <label className="ws-pages">
          {t("ws.pageFrom")}
          <input className="input" inputMode="numeric" value={from} onChange={(e) => setFrom(e.target.value.replace(/\D/g, ""))} onBlur={save} />
        </label>
        <label className="ws-pages">
          {t("ws.pageTo")}
          <input className="input" inputMode="numeric" value={to} onChange={(e) => setTo(e.target.value.replace(/\D/g, ""))} onBlur={save} />
        </label>
      </span>
      <span className="card-row small">
        {part.page_from !== null && (
          <span className="card-row">
            <input
              className="input ws-split-at"
              inputMode="numeric"
              placeholder={t("ws.splitAt")}
              aria-label={t("ws.splitAt")}
              value={at}
              onChange={(e) => setAt(e.target.value.replace(/\D/g, ""))}
            />
            <button className="link-button" type="button" disabled={!at} onClick={() => onSplit(Number(at))}>
              {t("ws.split")}
            </button>
          </span>
        )}
        {others.length > 0 && (
          <select className="input" aria-label={t("ws.moveTo")} value="" onChange={(e) => e.target.value && onMoveTo(Number(e.target.value))}>
            <option value="">{t("ws.moveTo")}</option>
            {others.map((u) => (
              <option key={u.id} value={u.id}>
                {u.title}
              </option>
            ))}
          </select>
        )}
        <button className="link-button" type="button" onClick={onRemove}>
          {t("ws.removePart")}
        </button>
      </span>
    </li>
  );
}

/* ---------------------------------------------------------------- right column */

function UnitPoints({ courseId, unitId }: { courseId: number; unitId: number }) {
  const { data, error, authError, reload } = useData(() => api.unitKnowledge(unitId), [unitId]);
  const [skipsShown, setSkipsShown] = useState(false);
  if (!data) return <Feedback error={error} authError={authError} />;
  const library = (
    <div className="stack stack-tight">
      <button className="link-button small" type="button" aria-expanded={skipsShown} onClick={() => setSkipsShown(!skipsShown)}>
        {skipsShown ? t("skip.hideLibrary") : t("skip.showLibrary")}
      </button>
      {skipsShown && <SkippedPoints courseId={courseId} />}
    </div>
  );
  if (data.points.length === 0)
    return (
      <div className="stack">
        <p className="muted">{t("ws.noPoints")}</p>
        {library}
      </div>
    );
  return (
    <div className="stack ws-points">
      {data.points.some((p) => waiting(p.body, p.tr)) && <p className="muted small">{t("lang.translating")}</p>}
      {data.points.map(inLang).map((p) => (
        <section key={p.id} className="stack stack-tight">
          <h3>
            <RichInline text={p.title} />
          </h3>
          <Rich text={p.body} />
          <span className="card-row">
            <span className="muted small">{t("knowledge.source", { source: p.source_hint || "-", n: p.questions })}</span>
            <SkipPoint pointId={p.id} skipped={Boolean(p.skipped)} onChanged={reload} />
          </span>
        </section>
      ))}
      {library}
    </div>
  );
}

function UnitPractice({ courseId, unit, onStart }: { courseId: number; unit: Unit; onStart: (id: number) => void }) {
  const [note, setNote] = useState<string | null>(null);
  const start = () =>
    void api
      .startPractice({ kind: "chapter", course_id: courseId, unit_id: unit.id, count: 20 })
      .then((p) => onStart(p.id))
      .catch((e: unknown) => setNote(t("error.generic", { detail: e instanceof Error ? e.message : String(e) })));
  return (
    <div className="stack">
      <p>{t("ws.practiceMeta", { questions: unit.questions, due: unit.due })}</p>
      <button className="button button-primary" type="button" disabled={unit.questions === 0} onClick={start}>
        {t("ws.practiceUnit")}
      </button>
      {unit.questions === 0 && <p className="muted small">{t("ws.practiceNone")}</p>}
      <button
        className="button"
        type="button"
        onClick={() => void api.learn(courseId).then(() => setNote(t("knowledge.queued")))}
      >
        {t("knowledge.more")}
      </button>
      {note && <p role="status" className="small">{note}</p>}
    </div>
  );
}

function UnitMistakes({ unitId }: { unitId: number }) {
  const { data, error, authError, reload } = useData(() => api.unitMistakes(unitId), [unitId]);
  if (!data) return <Feedback error={error} authError={authError} />;
  if (data.length === 0) return <p className="muted">{t("ws.noMistakes")}</p>;
  return (
    <ul className="stack">
      {data.map((q) => <MistakeCard key={q.id} question={q} onChanged={reload} />)}
    </ul>
  );
}

/* ---------------------------------------------------------------- the plan view */

function Plan({ courseId, data, onOpen }: { courseId: number; data: Units; onOpen: (unitId: number) => void }) {
  const knowledge = useData(() => api.knowledge(courseId), [courseId]);
  const [note, setNote] = useState<string | null>(null);
  const latest = knowledge.data?.batches[0];
  return (
    <div className="stack">
      <div className="card-row">
        <h2>{t("ws.view.plan")}</h2>
        <button className="button button-primary" type="button" onClick={() => void api.learn(courseId).then(() => setNote(t("knowledge.queued")))}>
          {t("knowledge.more")}
        </button>
      </div>
      {latest && (
        <p className="muted">{t(`knowledge.batch.${latest.status}`, { points: latest.points_added, questions: latest.questions_added })}</p>
      )}
      {note && <p role="status">{note}</p>}
      <ol className="group">
        {data.units.map((u, i) => (
          <li key={u.id} className="row">
            <div className="row-main">
              <button className="link-button" type="button" onClick={() => onOpen(u.id)}>
                {i + 1}. {u.title}
              </button>
              <span className="row-meta">{t("ws.planMeta", { points: u.points, questions: u.questions, due: u.due })}</span>
            </div>
            <span className="row-end muted small">{u.points === 0 ? t("ws.planTodo") : t("ws.planDone")}</span>
          </li>
        ))}
      </ol>
    </div>
  );
}

/* ---------------------------------------------------------------- the prompt compiler */

/** The course's subject (ARCHITECTURE 9.1): found by Main, changed by the student. */
function SubjectPick({ courseId }: { courseId: number }) {
  const all = useData(api.subjects, []);
  const mine = useData(() => api.courseSubject(courseId), [courseId]);
  if (!all.data || !mine.data) return null;
  const zh = lang() === "zh";
  return (
    <label className="subject-pick small" title={t(`ws.subjectBy.${mine.data.by ?? "none"}`)}>
      <span className="muted">{t("ws.subject")}</span>
      <select
        className="input"
        value={mine.data.subject ?? ""}
        onChange={(e) => void api.setCourseSubject(courseId, e.target.value).then(() => mine.reload())}
      >
        {!mine.data.subject && <option value="">{t("ws.subjectNone")}</option>}
        {[...new Set(all.data.map((s) => (zh ? s.area_zh : s.area_en)))].map((area) => (
          <optgroup key={area} label={area}>
            {(all.data ?? [])
              .filter((s) => (zh ? s.area_zh : s.area_en) === area)
              .map((s) => (
                <option key={s.id} value={s.id}>
                  {zh ? s.zh : s.en}
                </option>
              ))}
          </optgroup>
        ))}
      </select>
    </label>
  );
}

/** "让 Main 重新整理": subject, study order, units and lab descriptions, in the background. */
function Organize({ courseId, onDone }: { courseId: number; onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!busy) return undefined;
    const timer = window.setTimeout(() => {
      setBusy(false);
      onDone();
    }, 8000);
    return () => window.clearTimeout(timer);
  }, [busy, onDone]);
  return (
    <button className="link-button small" type="button" disabled={busy} onClick={() => void api.organizeCourse(courseId).then(() => setBusy(true))}>
      {busy ? t("ws.organizing") : t("ws.organize")}
    </button>
  );
}

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { api, inShell, type Course } from "../api";
import { t } from "../i18n";
import { useData } from "../useData";
import { useFlip } from "../useFlip";

/* The course list (DESIGN 课程列表的交互, owner 2026-11-21): grouped by term, a click opens
 * the course window, a long press drags to reorder, right click opens the actions, and
 * earlier terms live in the history panel. */

const HOLD_MS = 300;
const MOVE_TOLERANCE = 4; // px a press may wander and still be a click; beyond it, a drag

export function openCourseWindow(id: number): void {
  // The shell opens its own window for linja:// links (ARCHITECTURE §14); a browser gets a tab.
  if (inShell()) window.location.href = `linja://window/courses/${id}`;
  else window.open(`#/study/${id}`, "_blank", "noopener");
}

export function byTerm(courses: Course[]): { term: string; items: Course[] }[] {
  const groups: { term: string; items: Course[] }[] = [];
  for (const c of courses) {
    const g = groups.find((x) => x.term === c.term);
    if (g) g.items.push(c);
    else groups.push({ term: c.term, items: [c] });
  }
  return groups;
}

type Drag = { id: number; grabX: number; grabY: number; x: number; y: number };
type Press = { id: number; x: number; y: number; timer: number; el: HTMLElement };

/** One term's cards. A press without movement is a click (the course page opens); moving
 * a few pixels, or holding HOLD_MS, picks the card up. While dragging, the card follows
 * the pointer frame by frame through a direct transform; React re-renders only when the
 * card crosses into another slot, and the others slide aside (useFlip). */
export function SortableCourses({
  courses,
  onOrder,
  onMenu,
}: {
  courses: Course[];
  onOrder: (ids: number[]) => void;
  onMenu: (c: Course, x: number, y: number) => void;
}) {
  const [order, setOrder] = useState(courses.map((c) => c.id));
  const [dragging, setDragging] = useState<number | null>(null);
  const orderRef = useRef(order);
  orderRef.current = order;
  const press = useRef<Press | null>(null);
  const drag = useRef<Drag | null>(null);
  const frame = useRef(0);
  const cards = useRef(new Map<number, HTMLDivElement>());
  // Slot positions in page coordinates, taken at pick-up. Live positions move while the
  // other cards slide, which made the target swing back and forth.
  const slots = useRef<{ left: number; top: number; right: number; bottom: number }[]>([]);
  const grid = useFlip<HTMLDivElement>(order.join());

  useEffect(() => {
    setOrder(courses.map((c) => c.id)); // the server's order after a save or a refresh
  }, [courses]);

  const byId = new Map(courses.map((c) => [c.id, c]));
  const shown = order.map((id) => byId.get(id)).filter((c): c is Course => c !== undefined);

  const place = () => {
    frame.current = 0;
    const d = drag.current;
    if (!d) return;
    const el = cards.current.get(d.id);
    const slot = slots.current[orderRef.current.indexOf(d.id)];
    if (!el || !slot) return;
    const x = d.x + window.scrollX - d.grabX - slot.left;
    const y = d.y + window.scrollY - d.grabY - slot.top;
    el.style.transform = `translate3d(${x}px, ${y}px, 0) scale(1.03)`;
  };
  const schedule = () => {
    if (!frame.current) frame.current = window.requestAnimationFrame(place);
  };

  const pickUp = (x: number, y: number) => {
    const p = press.current;
    if (!p) return;
    window.clearTimeout(p.timer);
    const r = p.el.getBoundingClientRect();
    slots.current = orderRef.current.map((id) => {
      const b = cards.current.get(id)?.getBoundingClientRect();
      return b
        ? { left: b.left + window.scrollX, top: b.top + window.scrollY, right: b.right + window.scrollX, bottom: b.bottom + window.scrollY }
        : { left: 0, top: 0, right: 0, bottom: 0 };
    });
    drag.current = { id: p.id, grabX: p.x - r.left, grabY: p.y - r.top, x, y };
    setDragging(p.id);
    schedule();
  };

  const onPointerDown = (e: React.PointerEvent<HTMLDivElement>, id: number) => {
    if (e.button !== 0) return;
    const el = e.currentTarget;
    el.setPointerCapture(e.pointerId);
    const { clientX: x, clientY: y } = e;
    press.current = { id, x, y, el, timer: window.setTimeout(() => pickUp(x, y), HOLD_MS) };
  };

  const onPointerMove = (e: React.PointerEvent) => {
    const p = press.current;
    if (p && !drag.current && Math.hypot(e.clientX - p.x, e.clientY - p.y) > MOVE_TOLERANCE) {
      pickUp(e.clientX, e.clientY); // moving is dragging: no need to wait for the hold
    }
    const d = drag.current;
    if (!d) return;
    d.x = e.clientX;
    d.y = e.clientY;
    schedule();
    const px = e.clientX + window.scrollX;
    const py = e.clientY + window.scrollY;
    const at = slots.current.findIndex((s) => px >= s.left && px <= s.right && py >= s.top && py <= s.bottom);
    if (at >= 0 && orderRef.current[at] !== d.id) {
      const next = orderRef.current.filter((x) => x !== d.id);
      next.splice(at, 0, d.id);
      setOrder(next);
    }
  };

  const finish = (open: boolean) => {
    const p = press.current;
    press.current = null;
    if (p) window.clearTimeout(p.timer);
    const d = drag.current;
    if (d) {
      drag.current = null;
      window.cancelAnimationFrame(frame.current);
      frame.current = 0;
      const el = cards.current.get(d.id);
      if (el) el.style.transform = "";
      setDragging(null);
      if (orderRef.current.join() !== courses.map((c) => c.id).join()) onOrder(orderRef.current);
      return;
    }
    if (p && open) openCourseWindow(p.id); // a press without a drag: a click
  };

  // The dragged card's slot moves when the order changes: place it again at once.
  useLayoutEffect(() => {
    if (drag.current) place();
  }, [order]);

  return (
    <div className={`course-grid flip-list${dragging !== null ? " is-sorting" : ""}`} ref={grid}>
      {shown.map((c) => (
        <div
          key={c.id}
          ref={(el) => {
            if (el) cards.current.set(c.id, el);
            else cards.current.delete(c.id);
          }}
          data-flip={dragging === c.id ? undefined : c.id}
          className={`card course-card${dragging === c.id ? " is-dragging" : ""}`}
          role="button"
          tabIndex={0}
          title={t("courses.dragHint")}
          onPointerDown={(e) => onPointerDown(e, c.id)}
          onPointerMove={onPointerMove}
          onPointerUp={() => finish(true)}
          onPointerCancel={() => finish(false)}
          onLostPointerCapture={() => drag.current && finish(false)}
          onDragStart={(e) => e.preventDefault()}
          onContextMenu={(e) => {
            e.preventDefault();
            onMenu(c, e.clientX, e.clientY);
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              openCourseWindow(c.id);
            } else if (e.key === "ContextMenu" || (e.shiftKey && e.key === "F10")) {
              e.preventDefault();
              const r = e.currentTarget.getBoundingClientRect();
              onMenu(c, r.left + r.width / 2, r.top + r.height / 2);
            }
          }}
        >
          <CardBody c={c} />
        </div>
      ))}
    </div>
  );
}

function CardBody({ c }: { c: Course }) {
  return (
    <>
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
    </>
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

/** The right-click actions. Arrow keys move, Enter picks, Esc closes. */
export function CourseMenu({
  course,
  x,
  y,
  onClose,
  onDone,
}: {
  course: Course;
  x: number;
  y: number;
  onClose: () => void;
  onDone: (note: string) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState({ left: x, top: y });

  useLayoutEffect(() => {
    // Keep the whole card on screen.
    const el = ref.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    setPos({
      left: Math.max(8, Math.min(x, window.innerWidth - r.width - 8)),
      top: Math.max(8, Math.min(y, window.innerHeight - r.height - 8)),
    });
    el.querySelector<HTMLButtonElement>("button")?.focus();
  }, [x, y]);

  useEffect(() => {
    const away = (e: Event) => {
      if (!ref.current?.contains(e.target as Node)) onClose();
    };
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("pointerdown", away);
    document.addEventListener("keydown", key);
    window.addEventListener("scroll", onClose, true);
    window.addEventListener("blur", onClose);
    return () => {
      document.removeEventListener("pointerdown", away);
      document.removeEventListener("keydown", key);
      window.removeEventListener("scroll", onClose, true);
      window.removeEventListener("blur", onClose);
    };
  }, [onClose]);

  const code = course.code;
  const run = (work: Promise<unknown>, note?: string) => {
    onClose();
    void work.then(() => note && onDone(note)).catch((e: unknown) =>
      onDone(t("error.generic", { detail: e instanceof Error ? e.message : String(e) })),
    );
  };
  const isCurrent = course.current === 1 || course.pinned === 1;
  const items: { key: string; label: string; act: () => void }[] = [
    { key: "window", label: t("courses.menu.window"), act: () => (onClose(), openCourseWindow(course.id)) },
    { key: "folder", label: t("courses.menu.folder"), act: () => run(api.openFolder("course", course.id)) },
    {
      key: "download",
      label: t("courses.menu.download"),
      act: () => run(api.libraryDownloadAll(course.id), t("courses.note.download", { code })),
    },
    course.learning === "pending" || course.learning === "running"
      ? { key: "stop", label: t("courses.menu.stop"), act: () => run(api.stopLearning(course.id), t("courses.note.stopped", { code })) }
      : course.source === "self"
        ? // A course of one's own: the Coach cuts the lessons again, then prepares them (REQUIREMENTS §4.15).
          { key: "learn", label: t("courses.menu.coach"), act: () => run(api.selfReplan(course.id), t("courses.note.coach", { code })) }
        : { key: "learn", label: t("courses.menu.learn"), act: () => run(api.learn(course.id), t("courses.note.learn", { code })) },
    course.hidden
      ? { key: "unhide", label: t("courses.menu.unhide"), act: () => run(api.setCourseHidden(course.id, false)) }
      : { key: "hide", label: t("courses.menu.hide"), act: () => run(api.setCourseHidden(course.id, true), t("courses.note.hidden", { code })) },
    course.current === 1
      ? null
      : isCurrent
        ? { key: "unpin", label: t("courses.menu.unpin"), act: () => run(api.setCoursePinned(course.id, false)) }
        : { key: "pin", label: t("courses.menu.pin"), act: () => run(api.setCoursePinned(course.id, true), t("courses.note.pinned", { code })) },
  ].filter((i): i is { key: string; label: string; act: () => void } => i !== null);

  return (
    <div
      ref={ref}
      className="context-menu"
      role="menu"
      aria-label={t("courses.menu.label", { code })}
      style={{ left: pos.left, top: pos.top }}
      onKeyDown={(e) => {
        const buttons = Array.from(ref.current?.querySelectorAll<HTMLButtonElement>("button") ?? []);
        const at = buttons.indexOf(document.activeElement as HTMLButtonElement);
        if (e.key === "ArrowDown" || e.key === "ArrowUp") {
          e.preventDefault();
          const next = (at + (e.key === "ArrowDown" ? 1 : buttons.length - 1)) % buttons.length;
          buttons[next]?.focus();
        }
      }}
    >
      {items.map((i, n) => (
        <button
          key={i.key}
          type="button"
          role="menuitem"
          className={`context-item${i.key === "hide" ? " is-quiet" : ""}${n === 2 || n === 5 ? " has-gap" : ""}`}
          onClick={i.act}
        >
          {i.label}
        </button>
      ))}
    </div>
  );
}

/** Earlier terms and hidden courses; add one back, or show it again. */
export function HistoryPanel({
  onClose,
  onMenu,
  onChanged,
}: {
  onClose: () => void;
  onMenu: (c: Course, x: number, y: number) => void;
  onChanged: () => void;
}) {
  // Refreshes with the backend's events: a sync that is still listing the earlier terms
  // fills the panel while it is open (2026-11-22: it stayed empty).
  const { data: list, reload } = useData(api.courseHistory, []);
  useEffect(() => {
    const key = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [onClose]);

  const act = (work: Promise<{ current: Course[]; history: Course[] }>) =>
    void work.then(() => {
      reload();
      onChanged();
    });

  return (
    <>
      <div className="side-sheet-backdrop" onClick={onClose} aria-hidden="true" />
      <aside className="side-sheet" role="dialog" aria-modal="true" aria-labelledby="history-title">
        <div className="card-row">
          <h2 id="history-title">{t("courses.historyTitle")}</h2>
          <button className="button" type="button" onClick={onClose}>
            {t("courses.close")}
          </button>
        </div>
        <p className="muted small">{t("courses.historyIntro")}</p>
        {list === null ? null : list.length === 0 ? (
          <p className="muted">{t("courses.historyEmpty")}</p>
        ) : (
          byTerm(list).map((g) => (
            <section key={g.term} className="stack stack-tight">
              <h3 className="term-head">{g.term || t("courses.noTerm")}</h3>
              <div className="group">
                {g.items.map((c) => (
                  <div
                    key={c.id}
                    className="row"
                    onContextMenu={(e) => {
                      e.preventDefault();
                      onMenu(c, e.clientX, e.clientY);
                    }}
                  >
                    <div className="row-main">
                      <span>{c.code}</span>
                      <span className="row-meta">{c.name}</span>
                    </div>
                    <span className="row-end">
                      {c.hidden ? (
                        <button className="button" type="button" onClick={() => act(api.setCourseHidden(c.id, false))}>
                          {t("courses.menu.unhide")}
                        </button>
                      ) : (
                        <button className="button" type="button" onClick={() => act(api.setCoursePinned(c.id, true))}>
                          {t("courses.menu.pin")}
                        </button>
                      )}
                    </span>
                  </div>
                ))}
              </div>
            </section>
          ))
        )}
      </aside>
    </>
  );
}

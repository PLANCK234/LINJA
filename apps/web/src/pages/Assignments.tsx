import { useCallback, useState, type ReactNode } from "react";
import { api, type AssignmentSummary } from "../api";
import { ContextMenu } from "../components/ContextMenu";
import { StateBadge } from "../components/Status";
import { localTime, t } from "../i18n";
import { useData } from "../useData";
import { useFlip } from "../useFlip";
import { Feedback } from "./Feedback";
import { dueClass } from "./Today";

/* REQUIREMENTS §4.6.1-4.6.2 (2026-11-27). Main sorts what Canvas calls assignments: real work comes
 * first, in Main's own groups (homework, projects, peer review…), each open; what is not work
 * (notices, exam grades, attendance…) is in Main's groups below, closed until opened. Work without a
 * due date anywhere has its own closed group. Handed in, closed, long overdue, offline or hidden waits
 * under "More assignments", each with why. Before Main has sorted, the list is as Canvas gives it. */

const dueOf = (a: AssignmentSummary) => a.due_at ?? (a.stated_due ? a.stated_due : null);

function Fold({ title, hint, start = false, children }: { title: string; hint?: string; start?: boolean; children: ReactNode }) {
  const [open, setOpen] = useState(start);
  return (
    <div className="section stack stack-tight">
      <button className="button more-toggle" type="button" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        <span aria-hidden="true">{open ? "▾" : "▸"}</span> {title}
      </button>
      {open && (
        <>
          {hint && <p className="muted small">{hint}</p>}
          <div className="group">{children}</div>
        </>
      )}
    </div>
  );
}

function byGroup(list: AssignmentSummary[]): [string, AssignmentSummary[]][] {
  const out = new Map<string, AssignmentSummary[]>();
  for (const a of list) {
    const g = a.sort?.group ?? "";
    out.set(g, [...(out.get(g) ?? []), a]);
  }
  return [...out.entries()];
}

export function AssignmentsPage() {
  const { data, error, authError, reload } = useData(() => api.assignments(true), []);
  const [menu, setMenu] = useState<{ a: AssignmentSummary; x: number; y: number } | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const open = data?.filter((a) => a.active !== false) ?? [];
  const work = open;
  const dated = work.filter((a) => dueOf(a)).sort((x, y) => String(dueOf(x)).localeCompare(String(dueOf(y))));
  const undated = work.filter((a) => !dueOf(a));
  // Main read these as not work to hand in: grouped below, never reminded of.
  const other = data?.filter((a) => a.status === "not_work") ?? [];
  const rest = data?.filter((a) => a.active === false && a.status !== "not_work") ?? [];
  const list = useFlip<HTMLDivElement>(dated.map((a) => a.id).join());
  const close = useCallback(() => setMenu(null), []);
  if (!data) return <Feedback error={error} authError={authError} />;
  const hide = (a: AssignmentSummary, hidden: boolean) =>
    void api.hideAssignment(a.id, hidden).then(
      () => {
        setNote(hidden ? t("assignments.hiddenNote", { title: a.title }) : null);
        reload();
      },
      (e: unknown) => setNote(t("error.generic", { detail: e instanceof Error ? e.message : String(e) })),
    );
  const row = (a: AssignmentSummary) => (
    <a
      key={a.id}
      data-flip={a.id}
      className="row"
      href={`#/assignments/${a.id}`}
      title={a.sort?.why || undefined}
      onContextMenu={(e) => {
        e.preventDefault();
        setMenu({ a, x: e.clientX, y: e.clientY });
      }}
    >
      <div className="row-main">
        <span className={a.active === false ? "muted" : undefined}>{a.title}</span>
        <span className="row-meta">
          {a.course_code} ·{" "}
          <span className={a.status === "missing" ? "urgent" : dueClass(a.due_at)}>
            {a.due_at
              ? t("detail.due", { due: localTime(a.due_at) })
              : a.stated_due
                ? t("assignments.statedDue", { due: a.stated_due.replace("T", " ") })
                : t("detail.noDue")}
          </span>
          {a.active !== false && a.blocking_todos > 0 && <span className="attention"> · {t("assignments.needsYou", { n: a.blocking_todos })}</span>}
          {a.active === false && a.status && ` · ${t(`assignments.why.${a.status}`)}`}
        </span>
      </div>
      <span className="row-end">
        {a.status === "missing" ? (
          <span className="status status-urgent">{t("assignments.status.missing")}</span>
        ) : a.active === false && a.status && ["submitted", "graded", "excused"].includes(a.status) ? (
          <span className="status status-done">{t(`assignments.status.${a.status}`)}</span>
        ) : a.sort?.work === false ? null : (
          <StateBadge state={a.state} />
        )}
      </span>
    </a>
  );
  const groups = byGroup(dated);
  return (
    <div>
      <div className="card-row">
        <h1>{t("assignments.title")}</h1>
        {note && <span className="muted small" role="status">{note}</span>}
      </div>
      {open.length === 0 && <p className="muted section">{t("assignments.empty")}</p>}
      {dated.length > 0 &&
        (groups.length === 1 ? (
          <div className="group section flip-list" ref={list}>
            {dated.map(row)}
          </div>
        ) : (
          groups.map(([g, items]) => (
            <Fold key={`w-${g}`} title={`${g || t("assignments.unsorted")} (${items.length})`} start>
              {items.map(row)}
            </Fold>
          ))
        ))}
      {undated.length > 0 && (
        <Fold title={t("assignments.noDue", { n: undated.length })} hint={t("assignments.noDueHint")}>
          {undated.map(row)}
        </Fold>
      )}
      {byGroup(other).map(([g, items]) => (
        <Fold key={`o-${g}`} title={`${g || t("assignments.otherKinds")} (${items.length})`} hint={t("assignments.otherHint")}>
          {items.map(row)}
        </Fold>
      ))}
      {rest.length > 0 && (
        <Fold title={t("assignments.more", { n: rest.length })} hint={t("assignments.moreHint")}>
          {rest.map(row)}
        </Fold>
      )}
      {menu && (
        <ContextMenu
          x={menu.x}
          y={menu.y}
          label={menu.a.title}
          onClose={close}
          items={[
            { key: "open", label: t("assignments.menu.open"), act: () => (window.location.hash = `#/assignments/${menu.a.id}`) },
            menu.a.hidden
              ? { key: "show", label: t("assignments.menu.show"), act: () => hide(menu.a, false) }
              : { key: "hide", label: t("assignments.menu.hide"), act: () => hide(menu.a, true), quiet: true },
          ]}
        />
      )}
    </div>
  );
}

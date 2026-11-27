import { useCallback, useState } from "react";
import { api, type AssignmentSummary } from "../api";
import { ContextMenu } from "../components/ContextMenu";
import { StateBadge } from "../components/Status";
import { localTime, t } from "../i18n";
import { useData } from "../useData";
import { useFlip } from "../useFlip";
import { Feedback } from "./Feedback";
import { dueClass } from "./Today";

/* REQUIREMENTS §4.6.1 (2026-11-27): what still needs doing is shown; what is handed in, closed,
 * long overdue, offline or hidden by the student waits under "More assignments", each with why.
 * Items without a due date (attendance, participation, notices posted as assignments) have their own
 * group, closed until opened, so they do not bury what is due. */

export function AssignmentsPage() {
  const [more, setMore] = useState(false);
  const [undated, setUndated] = useState(false);
  const { data, error, authError, reload } = useData(() => api.assignments(true), []);
  const [menu, setMenu] = useState<{ a: AssignmentSummary; x: number; y: number } | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const open = data?.filter((a) => a.active !== false) ?? [];
  const shown = open.filter((a) => a.due_at);
  const noDue = open.filter((a) => !a.due_at);
  const rest = data?.filter((a) => a.active === false) ?? [];
  const list = useFlip<HTMLDivElement>(shown.map((a) => a.id).join());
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
            {a.due_at ? t("detail.due", { due: localTime(a.due_at) }) : t("detail.noDue")}
          </span>
          {a.active !== false && a.blocking_todos > 0 && <span className="attention"> · {t("assignments.needsYou", { n: a.blocking_todos })}</span>}
          {a.active === false && a.status && ` · ${t(`assignments.why.${a.status}`)}`}
        </span>
      </div>
      <span className="row-end">
        {a.status === "missing" ? <span className="status status-urgent">{t("assignments.status.missing")}</span> : a.active === false && a.status && ["submitted", "graded", "excused"].includes(a.status) ? <span className="status status-done">{t(`assignments.status.${a.status}`)}</span> : <StateBadge state={a.state} />}
      </span>
    </a>
  );
  return (
    <div>
      <div className="card-row">
        <h1>{t("assignments.title")}</h1>
        {note && <span className="muted small" role="status">{note}</span>}
      </div>
      {open.length === 0 ? (
        <p className="muted section">{t("assignments.empty")}</p>
      ) : (
        shown.length > 0 && (
          <div className="group section flip-list" ref={list}>
            {shown.map(row)}
          </div>
        )
      )}
      {noDue.length > 0 && (
        <div className="section stack stack-tight">
          <button className="button more-toggle" type="button" aria-expanded={undated} onClick={() => setUndated((u) => !u)}>
            <span aria-hidden="true">{undated ? "▾" : "▸"}</span> {t("assignments.noDue", { n: noDue.length })}
          </button>
          {undated && (
            <>
              <p className="muted small">{t("assignments.noDueHint")}</p>
              <div className="group">{noDue.map(row)}</div>
            </>
          )}
        </div>
      )}
      {rest.length > 0 && (
        <div className="section stack stack-tight">
          <button className="button more-toggle" type="button" aria-expanded={more} onClick={() => setMore((m) => !m)}>
            <span aria-hidden="true">{more ? "▾" : "▸"}</span> {t("assignments.more", { n: rest.length })}
          </button>
          {more && (
            <>
              <p className="muted small">{t("assignments.moreHint")}</p>
              <div className="group">{rest.map(row)}</div>
            </>
          )}
        </div>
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

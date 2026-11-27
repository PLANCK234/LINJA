import { useEffect, useState } from "react";
import type { ChatMessage, RunActivity, WorkStep } from "../api";
import { clockTime, t } from "../i18n";
import { AgentFace } from "./AgentFace";

/** The chat's timeline: messages with the run's work log in between (REQUIREMENTS §4.12,
 * DESIGN 作业详情 工作记录). While the run works, its steps sit where they happened;
 * afterwards the whole log folds into one line that can be opened again. */
export type TimelineItem =
  | { type: "message"; at: string; message: ChatMessage }
  | { type: "steps"; at: string; steps: WorkStep[]; last: boolean }
  | { type: "summary"; at: string };

const VISIBLE_ACTIVITY = 3;

export function timeline(messages: ChatMessage[], act: RunActivity | null, open: boolean): TimelineItem[] {
  const live = act?.run?.status === "running";
  const flat: { at: string; rank: number; item: TimelineItem | WorkStep }[] = messages.map((m) => ({
    at: m.created_at,
    rank: 1,
    item: { type: "message", at: m.created_at, message: m },
  }));
  if (act?.run && act.steps.length) {
    if (live || open) for (const s of act.steps) flat.push({ at: s.at, rank: 0, item: s });
    else
      flat.push({
        at: act.run.started_at,
        rank: 0,
        item: { type: "summary", at: act.run.started_at },
      });
  }
  // Same second: the step (e.g. Main's decision) reads before the report Main wrote about it.
  flat.sort((a, b) => (a.at === b.at ? a.rank - b.rank : a.at < b.at ? -1 : 1));
  const out: TimelineItem[] = [];
  for (const { item } of flat) {
    if ("type" in item) {
      out.push(item);
      continue;
    }
    const prev = out[out.length - 1];
    if (prev?.type === "steps") prev.steps.push(item);
    else out.push({ type: "steps", at: item.at, steps: [item], last: false });
  }
  const lastSteps = [...out].reverse().find((i) => i.type === "steps");
  if (lastSteps?.type === "steps") lastSteps.last = true;
  return out;
}

function stepText(s: WorkStep): string {
  switch (s.kind) {
    case "run_started":
      return t("work.run_started");
    case "step":
      return t(`work.step.${s.detail.state ?? ""}`, {
        round: s.detail.round ?? 1,
      });
    case "decided":
      return t("work.decided", {
        action: t(`work.action.${s.detail.action ?? ""}`),
      });
    case "ended":
      return t(`work.ended.${s.detail.state ?? ""}`);
    default:
      return t(`work.${s.kind}`);
  }
}

/** m:ss, and h:mm:ss past an hour (a Solver round can run that long). */
function minutesSince(iso: string, now: number): string {
  const s = Math.max(0, Math.floor((now - new Date(iso).getTime()) / 1000));
  const two = (n: number) => String(n).padStart(2, "0");
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  return h > 0 ? `${h}:${two(m)}:${two(s % 60)}` : `${m}:${two(s % 60)}`;
}

/** Re-render every second while something is running, for the elapsed time. */
export function useTicking(on: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!on) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [on]);
  return now;
}

function Row({ s, live, now }: { s: WorkStep; live: boolean; now: number }) {
  const what = s.kind === "activity" ? s.detail.what : null;
  return (
    <div className={`work-row${live ? " is-live" : ""}`} role="listitem">
      <span className="work-time">{clockTime(s.at)}</span>
      <AgentFace role={s.role} mood={live ? "working" : "idle"} size={16} />
      <span className="work-text">
        {what === "command" || what === "file" ? (
          <>
            {t(`work.activity.${what}`)} <code>{s.text}</code>
          </>
        ) : what === "note" ? (
          s.text
        ) : (
          stepText(s)
        )}
      </span>
      {live && (
        <span className="work-elapsed">
          <span className="dot dot-filled dot-breathing" aria-hidden="true" />
          {minutesSince(s.at, now)}
        </span>
      )}
    </div>
  );
}

/** One stretch of steps between two messages; long Solver stretches show the newest few. */
export function WorkSteps({
  steps,
  live,
  now,
  omitted,
}: {
  steps: WorkStep[];
  live: boolean;
  now: number;
  omitted: number; // the oldest Solver steps the backend left out (only the first stretch has them)
}) {
  const [expanded, setExpanded] = useState(false);
  // Fold each run of consecutive Solver activity to its newest lines.
  const rows: (WorkStep | { more: number })[] = [];
  let i = 0;
  while (i < steps.length) {
    const first = steps[i];
    if (first === undefined) break;
    if (first.kind !== "activity") {
      rows.push(first);
      i++;
      continue;
    }
    let j = i;
    while (j < steps.length && steps[j]?.kind === "activity") j++;
    const stretch = steps.slice(i, j);
    if (!expanded && stretch.length > VISIBLE_ACTIVITY) {
      rows.push({ more: stretch.length });
      rows.push(...stretch.slice(-VISIBLE_ACTIVITY));
    } else rows.push(...stretch);
    i = j;
  }
  return (
    <div className="work-log" role="list" aria-label={t("work.summaryShort", { n: steps.length })}>
      {expanded && omitted > 0 && <p className="work-more muted">{t("work.older", { n: omitted })}</p>}
      {rows.map((r, n) =>
        "more" in r ? (
          <button key={`more-${n}`} className="work-more" type="button" onClick={() => setExpanded(true)}>
            {t("work.expand", { n: r.more })}
          </button>
        ) : (
          <Row key={`${r.at}-${n}`} s={r} live={live && n === rows.length - 1} now={now} />
        ),
      )}
      {expanded && (
        <button className="work-more" type="button" onClick={() => setExpanded(false)}>
          {t("work.collapse")}
        </button>
      )}
    </div>
  );
}

export function WorkSummary({ act, onOpen }: { act: RunActivity; onOpen: () => void }) {
  const run = act.run;
  if (!run) return null;
  const end = run.finished_at ?? act.steps[act.steps.length - 1]?.at ?? run.started_at;
  const minutes = Math.max(1, Math.round((new Date(end).getTime() - new Date(run.started_at).getTime()) / 60000));
  const n = act.steps.length - act.steps.filter((s) => s.kind === "activity").length + act.activity_total;
  return (
    <button className="work-summary" type="button" onClick={onOpen}>
      <AgentFace role="main" mood="idle" size={16} />
      {t("work.summary", { n, min: minutes })}
    </button>
  );
}

export function QueueLine({ queue }: { queue: NonNullable<RunActivity["queue"]> }) {
  const text =
    queue.blocked
      ? t(`usage.blocked.${queue.blocked}`)
      : queue.ahead > 0
      ? t("work.queue", { ahead: queue.ahead, running: queue.running, limit: queue.limit })
      : queue.running >= queue.limit
        ? t("work.queueNext", { running: queue.running, limit: queue.limit })
        : t("work.queueStarting");
  return (
    <div className="work-row work-queue" role="status">
      <span className="dot" aria-hidden="true" />
      <AgentFace role="main" mood="idle" size={16} />
      <span className="work-text">{text}</span>
    </div>
  );
}

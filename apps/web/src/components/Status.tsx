import { t } from "../i18n";

// QUEUED is told apart (DESIGN 状态与来源的表达, 2026-11-19): waiting is not working.
const IN_PROGRESS = new Set(["ANALYZING", "SOLVING", "REVIEWING", "DISTILLING"]);

/** Assignment state as text plus a glyph, never colour alone (DESIGN.md §5 table). */
export function StateBadge({ state }: { state: string }) {
  let tone = "status-idle";
  let dot = "dot";
  if (state === "READY") [tone, dot] = ["status-done", "dot dot-filled"];
  else if (state === "READY_PARTIAL") [tone, dot] = ["status-attention", "dot dot-half"];
  else if (state === "BLOCKED") [tone, dot] = ["status-attention", "dot"];
  else if (state === "FAILED") [tone, dot] = ["status-urgent", "dot"];
  else if (IN_PROGRESS.has(state)) [tone, dot] = ["status-idle", "dot dot-filled dot-breathing"];
  return (
    <span className={`status ${tone}`}>
      <span className={dot} aria-hidden="true" />
      {t(`state.${state}`)}
    </span>
  );
}

/** Submission state: confirmed shows a check, unconfirmed a question mark in brick red. */
export function SubmissionBadge({ status }: { status: string | null }) {
  if (!status) return <span className="status status-idle">{t("submission.none")}</span>;
  if (status === "CONFIRMED")
    return (
      <span className="status status-done">
        <span aria-hidden="true">✓</span>
        {t("submission.CONFIRMED")}
      </span>
    );
  if (status === "UNCONFIRMED" || status === "FAILED")
    return (
      <span className="status status-urgent">
        <span aria-hidden="true">?</span>
        {t(`submission.${status}`)}
      </span>
    );
  return <span className="status status-attention">{t(`submission.${status}`)}</span>;
}

/** Origin of a version: square "AI", round "我", combined "混合". */
export function OriginTag({ origin }: { origin: "ai" | "user" | "mixed" }) {
  const cls = origin === "ai" ? "tag tag-ai" : origin === "user" ? "tag tag-user" : "tag tag-mixed";
  return <span className={cls}>{t(`origin.${origin}`)}</span>;
}

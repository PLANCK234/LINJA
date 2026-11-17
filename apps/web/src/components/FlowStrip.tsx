import { Fragment } from "react";
import { api, type FlowStep } from "../api";
import { t } from "../i18n";
import { useData } from "../useData";

/** The multi-agent relay of the latest run (DESIGN 作业详情): Main -> Solver -> Teacher
 * -> Coach, each with the model it used. Display only. */
export function FlowStrip({ id }: { id: number }) {
  const { data } = useData(() => api.flow(id), [id]);
  if (!data) return null;
  return (
    <div className="flow" aria-label={t("flow.label")}>
      {data.steps.map((s, i) => (
        <Fragment key={`${s.role}-${s.step}`}>
          {i > 0 && (
            <span className="flow-arrow" aria-hidden="true">
              →
            </span>
          )}
          <span className={`flow-step is-${s.status}`}>
            <StepGlyph status={s.status} />
            <b>{t(`role.${s.role}`)}</b>
            <span>{t(`flow.step.${s.step}`)}</span>
            {s.model && <span className="mono">{s.model}</span>}
            {s.status !== "done" && s.status !== "pending" && s.status !== "active" && (
              <span>{t(`flow.status.${s.status}`)}</span>
            )}
            {s.step === "solve" && (s.rounds ?? 0) > 1 && <span>{t("flow.rounds", { n: s.rounds ?? 0 })}</span>}
          </span>
        </Fragment>
      ))}
    </div>
  );
}

function StepGlyph({ status }: { status: FlowStep["status"] }) {
  // Filled = done, breathing = in progress, hollow = not reached (DESIGN 作业详情).
  if (status === "done") return <span className="dot dot-filled" aria-hidden="true" />;
  if (status === "active") return <span className="dot dot-filled dot-breathing" aria-hidden="true" />;
  return <span className="dot" aria-hidden="true" />;
}

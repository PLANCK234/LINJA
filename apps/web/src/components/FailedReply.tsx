import { t } from "../i18n";

/* A reply that did not come (AGENTS 错误必须可追踪: say what happened and what to do next).
 * The raw error from the AI command line is kept, folded, for whoever needs it. */

const CAUSES: [RegExp, string][] = [
  [/model_not_found|model is not supported|unknown model|does not exist/i, "chat.fail.model"],
  [/usage limit|rate limit|quota|too many requests|\b429\b/i, "chat.fail.quota"],
  [/not logged in|log ?in required|unauthori[sz]ed|\b401\b/i, "chat.fail.login"],
  [/timed? ?out|timeout/i, "chat.fail.timeout"],
];

/** The student's own limit (REQUIREMENTS §7.1): the reason code the backend gives. */
const LIMIT = /^UsageLimit: (paused|daily)/;

export function FailedReply({ who, detail }: { who: string; detail: string }) {
  const limit = LIMIT.exec(detail);
  if (limit) return <p className="failed-reply">{t(`usage.blocked.${limit[1]}`)}</p>;
  const key = CAUSES.find(([re]) => re.test(detail))?.[1] ?? "chat.fail.other";
  return (
    <div className="failed-reply">
      <p>{t(key, { who })}</p>
      {detail && (
        <details>
          <summary className="small muted">{t("chat.fail.details")}</summary>
          <pre className="failed-detail">{detail}</pre>
        </details>
      )}
    </div>
  );
}

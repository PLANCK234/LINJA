import { Rich } from "./Rich";
import { FailedReply } from "./FailedReply";
import { useEffect, useMemo, useRef, useState } from "react";
import { api, type ChatMessage } from "../api";
import { localTime, t } from "../i18n";
import { useData } from "../useData";
import { AgentFace } from "./AgentFace";
import { QueueLine, WorkSteps, WorkSummary, timeline, useTicking } from "./WorkLog";

/** Talk to Main (REQUIREMENTS §4.12): questions, the AI-use statement in the student's
 * own words, changes Main hands to the Solver; then one click to revise the latest version. */
export function SolverChat({
  id,
  canRevise,
  mode = "",
  onModeDone,
}: {
  id: number;
  canRevise: boolean;
  /** "redo" / "carry_on": the next message starts that work, with the student's words as its goal. */
  mode?: "" | "redo" | "carry_on";
  onModeDone?: () => void;
}) {
  const { data, reload } = useData(() => api.chat(id), [id]);
  // Main's workflow, live (REQUIREMENTS §4.12, owner 2026-11-19).
  const { data: act } = useData(() => api.activity(id), [id]);
  const [logOpen, setLogOpen] = useState(false);
  useEffect(() => {
    setLogOpen(false); // another assignment starts folded
  }, [id]);
  const live = act?.run?.status === "running";
  const now = useTicking(live);
  const items = useMemo(() => timeline(data ?? [], act, logOpen), [data, act, logOpen]);
  const firstStepsAt = items.find((i) => i.type === "steps")?.at;
  const omitted = act ? act.activity_total - act.steps.filter((x) => x.kind === "activity").length : 0;
  const [text, setText] = useState("");
  const [note, setNote] = useState<string | null>(null);
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    // A block, not an expression: scrollIntoView returns a Promise in recent Chromium, and
    // React would take a returned value for a cleanup function.
    void end.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [data?.length, act?.steps.length]);

  const box = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (mode) box.current?.focus();
  }, [mode]);
  const send = () => {
    const body = text.trim();
    if (!body) return;
    setText("");
    void api
      .sendChat(id, body, mode)
      .then(() => {
        if (mode) {
          setNote(t("chat.mode.queued"));
          onModeDone?.();
        }
        reload();
      })
      .catch((e: unknown) => setNote(t("error.generic", { detail: e instanceof Error ? e.message : String(e) })));
  };
  const modeKey = mode === "redo" ? "redo" : "carryOn";
  const revise = () =>
    void api
      .revise(id)
      .then(() => setNote(t("chat.reviseQueued")))
      .catch((e: unknown) => setNote(t("error.generic", { detail: e instanceof Error ? e.message : String(e) })));

  return (
    <div className="chat card">
      <div className="chat-log" aria-live="polite">
        {(data ?? []).length === 0 && (
          <div className="chat-empty">
            <AgentFace role="main" mood="idle" size={48} />
            <p className="muted">{t("chat.empty")}</p>
          </div>
        )}
        {items.map((item) =>
          item.type === "message" ? (
            <Message key={`m-${item.message.id}`} m={item.message} />
          ) : item.type === "summary" ? (
            act && <WorkSummary key={`s-${item.at}`} act={act} onOpen={() => setLogOpen(true)} />
          ) : (
            <WorkSteps
              key={`w-${item.at}`}
              steps={item.steps}
              live={live && item.last}
              now={now}
              omitted={item.at === firstStepsAt ? omitted : 0}
            />
          ),
        )}
        {act?.queue && <QueueLine queue={act.queue} />}
        {logOpen && !live && act?.run && act.steps.length > 0 && (
          <button className="work-more" type="button" onClick={() => setLogOpen(false)}>
            {t("work.collapseLog")}
          </button>
        )}
        <div ref={end} />
      </div>
      <div className="chat-input">
        {mode && (
          <div className="chat-mode" role="status">
            <p className="small">{t(`chat.mode.${modeKey}`)}</p>
            <button className="link-button small" type="button" onClick={onModeDone}>
              {t("chat.mode.cancel")}
            </button>
          </div>
        )}
        <textarea
          ref={box}
          className="answer-box"
          rows={mode ? 4 : 2}
          aria-label={mode ? t(`chat.mode.${modeKey}`) : t("chat.placeholder")}
          placeholder={mode ? t(`chat.mode.${modeKey}Example`) : t("chat.placeholder")}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              send();
            }
          }}
        />
        <div className="card-row">
          <button className="button button-primary" type="button" disabled={!text.trim()} onClick={send}>
            {mode ? t(`chat.mode.${modeKey}Send`) : t("chat.send")}
          </button>
          <button className="button" type="button" disabled={!canRevise} onClick={revise} title={t("chat.reviseHint")}>
            {t("chat.revise")}
          </button>
        </div>
        {note && <p role="status">{note}</p>}
      </div>
    </div>
  );
}

function Message({ m }: { m: ChatMessage }) {
  return m.speaker === "main" && m.kind === "instruction" ? (
    // What Main told the Solver to do (REQUIREMENTS §4.12).
    <div className="msg msg-order">
      <span className="msg-who">{t("chat.toSolver")}</span>
      <Rich text={m.body} />
    </div>
  ) : m.speaker === "main" ? (
    <div className={`msg msg-main is-${m.status}`}>
      <AgentFace role="main" mood={m.status === "pending" ? "working" : "idle"} size={32} />
      <div>
        <span className="msg-who">{t("chat.main")}</span>
        {m.status === "pending" ? (
          <span className="bubble bubble-main bubble-inline" aria-label={t("chat.thinking")}>
            <i />
            <i />
            <i />
          </span>
        ) : m.status === "failed" ? (
          <FailedReply who="Main" detail={m.body} />
        ) : (
          <Rich text={m.body} />
        )}
        <span className="msg-time">{localTime(m.created_at)}</span>
      </div>
    </div>
  ) : m.speaker === "user" ? (
    <div className="msg msg-user">
      <p>{m.body}</p>
      <span className="msg-time">{localTime(m.created_at)}</span>
    </div>
  ) : (
    <div className={`msg msg-solver is-${m.status}`}>
      <AgentFace role="solver" mood={m.status === "pending" ? "working" : "idle"} size={32} />
      <div>
        {m.status === "pending" ? (
          <span className="bubble bubble-solver bubble-inline" aria-label={t("chat.thinking")}>
            <i />
            <i />
            <i />
          </span>
        ) : m.status === "failed" ? (
          <FailedReply who="Solver" detail={m.body} />
        ) : (
          <Rich text={m.body} />
        )}
      </div>
    </div>
  );
}

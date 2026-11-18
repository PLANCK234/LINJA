import { Rich } from "./Rich";
import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { localTime, t } from "../i18n";
import { useData } from "../useData";
import { AgentFace } from "./AgentFace";

/** Talk to the Solver (REQUIREMENTS §4.12): questions, the AI-use statement in the
 * student's own words, changes; then one click to revise the latest version. */
export function SolverChat({ id, canRevise }: { id: number; canRevise: boolean }) {
  const { data, reload } = useData(() => api.chat(id), [id]);
  const [text, setText] = useState("");
  const [note, setNote] = useState<string | null>(null);
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    // A block, not an expression: scrollIntoView returns a Promise in recent Chromium, and
    // React would take a returned value for a cleanup function.
    void end.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [data?.length]);

  const send = () => {
    const body = text.trim();
    if (!body) return;
    setText("");
    void api
      .sendChat(id, body)
      .then(reload)
      .catch((e: unknown) => setNote(t("error.generic", { detail: e instanceof Error ? e.message : String(e) })));
  };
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
        {(data ?? []).map((m) =>
          m.speaker === "main" && m.kind === "instruction" ? (
            // What Main told the Solver to do (REQUIREMENTS §4.12).
            <div key={m.id} className="msg msg-order">
              <span className="msg-who">{t("chat.toSolver")}</span>
              <Rich text={m.body} />
            </div>
          ) : m.speaker === "main" ? (
            <div key={m.id} className={`msg msg-main is-${m.status}`}>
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
                  <p>{t("chat.failed", { detail: m.body })}</p>
                ) : (
                  <Rich text={m.body} />
                )}
                <span className="msg-time">{localTime(m.created_at)}</span>
              </div>
            </div>
          ) : m.speaker === "user" ? (
            <div key={m.id} className="msg msg-user">
              <p>{m.body}</p>
              <span className="msg-time">{localTime(m.created_at)}</span>
            </div>
          ) : (
            <div key={m.id} className={`msg msg-solver is-${m.status}`}>
              <AgentFace role="solver" mood={m.status === "pending" ? "working" : "idle"} size={32} />
              <div>
                {m.status === "pending" ? (
                  <span className="bubble bubble-solver bubble-inline" aria-label={t("chat.thinking")}>
                    <i />
                    <i />
                    <i />
                  </span>
                ) : m.status === "failed" ? (
                  <p>{t("chat.failed", { detail: m.body })}</p>
                ) : (
                  <Rich text={m.body} />
                )}
              </div>
            </div>
          ),
        )}
        <div ref={end} />
      </div>
      <div className="chat-input">
        <textarea
          className="answer-box"
          rows={2}
          aria-label={t("chat.placeholder")}
          placeholder={t("chat.placeholder")}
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
            {t("chat.send")}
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

import { useEffect, useMemo, useRef, useState } from "react";
import { api, type CourseChatMessage, type Slide } from "../api";
import { AgentFace } from "../components/AgentFace";
import { Rich } from "../components/Rich";
import { FailedReply } from "../components/FailedReply";
import { localTime, t } from "../i18n";
import { useData } from "../useData";

/** The Coach chat of a course (REQUIREMENTS §4.10.0): in the course workspace's right
 * column, told which material is open so "这一页" means something. */
export function CoachChat({ id, activeSlide, onOpen }: { id: number; activeSlide: Slide | null; onOpen: (s: Slide) => void }) {
  const { data, reload } = useData(() => api.courseChat(id), [id]);
  // Shown at once while the request is on its way (REQUIREMENTS §4.10.0 回答要快).
  const [sent, setSent] = useState<CourseChatMessage[]>([]);
  const sentAfter = useRef(0);
  const shown = useMemo(() => [...(data ?? []), ...sent], [data, sent]);
  const [text, setText] = useState("");
  const [note, setNote] = useState<string | null>(null);
  const end = useRef<HTMLDivElement>(null);
  const seen = useRef<number | null>(null);

  // Slides the Coach opens appear next to the chat; ones from before this window opened do not.
  useEffect(() => {
    if (!data) return;
    const newest = data.reduce((m, x) => Math.max(m, x.id), 0);
    if (seen.current !== null) {
      for (const m of data) if (m.id > seen.current && m.kind === "open_slides") for (const s of m.slides ?? []) onOpen(s);
    }
    seen.current = newest;
  }, [data]);

  // The stored copy replaces the one shown ahead of time.
  useEffect(() => {
    const first = sent[0];
    if (first && data?.some((m) => m.speaker === "user" && m.id > sentAfter.current && m.body === first.body))
      setSent([]);
  }, [data, sent]);

  useEffect(() => {
    void end.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [shown.length]);

  const send = (body: string) => {
    const msg = body.trim();
    if (!msg) return;
    setText("");
    const at = new Date().toISOString();
    sentAfter.current = (data ?? []).reduce((m, x) => Math.max(m, x.id), 0);
    setSent([
      { id: -1, speaker: "user", kind: "message", body: msg, status: "done", created_at: at },
      { id: -2, speaker: "coach", kind: "message", body: "", status: "pending", created_at: at },
    ]);
    void api
      .sendCourseChat(id, msg, activeSlide?.id)
      .then(reload)
      .catch((e: unknown) => {
        setSent([]);
        setText(msg); // nothing lost: the question goes back into the box
        setNote(t("error.generic", { detail: e instanceof Error ? e.message : String(e) }));
      });
  };
  const waiting = useMemo(() => shown.some((m) => m.status === "pending"), [shown]);
  const quick = [
    t("study.ask.chapter"),
    activeSlide ? t("study.ask.slide", { title: activeSlide.title }) : t("study.ask.slideNone"),
    t("study.ask.mistakes"),
  ];

  return (
    <div className="chat study-log">
      <div className="chat-log" aria-live="polite">
        {shown.length === 0 && (
          <div className="chat-empty">
            <AgentFace role="coach" mood="idle" size={48} />
            <p className="muted">{t("study.empty")}</p>
          </div>
        )}
        {shown.map((m) => (
          <Message key={m.id} m={m} onOpen={onOpen} />
        ))}
        <div ref={end} />
      </div>
      <div className="chat-input">
        <div className="quick-asks">
          {quick.map((q) => (
            <button key={q} className="ask-chip" type="button" disabled={waiting} onClick={() => send(q)}>
              {q}
            </button>
          ))}
        </div>
        <textarea
          className="answer-box"
          rows={2}
          aria-label={t("study.placeholder")}
          placeholder={t("study.placeholder")}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              send(text);
            }
          }}
        />
        <div className="card-row">
          <span className="muted small">{t("study.keys")}</span>
          <button className="button button-primary" type="button" disabled={!text.trim()} onClick={() => send(text)}>
            {t("chat.send")}
          </button>
        </div>
        {note && <p role="status">{note}</p>}
      </div>
    </div>
  );
}

function Message({ m, onOpen }: { m: CourseChatMessage; onOpen: (s: Slide) => void }) {
  if (m.kind === "open_slides") {
    return (
      <p className="msg-note small">
        {t("study.opened")}{" "}
        {(m.slides ?? []).map((s) => (
          <button key={s.id} className="link-button" type="button" onClick={() => onOpen(s)}>
            {s.title}
          </button>
        ))}
      </p>
    );
  }
  if (m.kind === "learning") {
    return <p className="msg-note small">{m.body ? t("study.learning", { focus: m.body }) : t("study.learningPlain")}</p>;
  }
  if (m.speaker === "user") {
    return (
      <div className="msg msg-user">
        <p>{m.body}</p>
        <span className="msg-time">{localTime(m.created_at)}</span>
      </div>
    );
  }
  const role = m.speaker === "main" ? "main" : "coach";
  return (
    <div className={`msg msg-${role} is-${m.status}`}>
      <AgentFace role={role} mood={m.status === "pending" ? "working" : "idle"} size={32} />
      <div>
        <span className="msg-who">{t(role === "main" ? "study.main" : "study.coach")}</span>
        {m.status === "pending" ? (
          <span className="bubble bubble-inline" aria-label={t("chat.thinking")}>
            <i />
            <i />
            <i />
          </span>
        ) : m.status === "failed" ? (
          <FailedReply who={role === "main" ? "Main" : "Coach"} detail={m.body} />
        ) : (
          <Rich text={m.body} />
        )}
        <span className="msg-time">{localTime(m.created_at)}</span>
      </div>
    </div>
  );
}

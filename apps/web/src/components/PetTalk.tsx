import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { t } from "../i18n";
import { RichInline } from "./Rich";

/* Talking to the pet in its own window (DESIGN 五只桌宠与形态 对话): a line in, Main's answer in
 * the pet's voice out, with what to do while saying it. The whole conversation is on the
 * companion page; here only the last answer. */

const POLL_MS = 1500;
const GIVE_UP_MS = 3 * 60_000;

export function PetTalk({
  name,
  onClose,
  onWaiting,
  onReply,
  open,
}: {
  name: string;
  onClose: () => void;
  onWaiting: () => void;
  /** The cue to answer with (petLife.ts). */
  onReply: (motion: string) => void;
  open: (href: string) => { href: string; target?: string };
}) {
  const [text, setText] = useState("");
  const [waiting, setWaiting] = useState(false);
  const [reply, setReply] = useState<{ body: string; href: string } | null>(null);
  const [error, setError] = useState("");
  const timer = useRef(0);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    input.current?.focus();
    return () => window.clearTimeout(timer.current);
  }, []);

  const wait = (id: number, since: number) => {
    timer.current = window.setTimeout(() => {
      api
        .petChat()
        .then((lines) => {
          const got = lines.find((l) => l.id === id);
          if (got?.status === "done") {
            setWaiting(false);
            setReply({ body: got.body ?? "", href: got.href });
            onReply(got.motion);
          } else if (got?.status === "failed") {
            setWaiting(false);
            setError(t("pet.chat.failed", { why: got.body ?? "" }));
          } else if (Date.now() - since > GIVE_UP_MS) {
            setWaiting(false);
            setError(t("pet.chat.slow"));
          } else wait(id, since);
        })
        .catch(() => wait(id, since));
    }, POLL_MS);
  };

  const send = (said: string) => {
    if (!said.trim() || waiting) return;
    setError("");
    setReply(null);
    setWaiting(true);
    setText("");
    onWaiting();
    api
      .petChatPost(said.trim())
      .then(({ reply_id }) => wait(reply_id, Date.now()))
      .catch((e: unknown) => {
        setWaiting(false);
        setError(e instanceof Error ? e.message : String(e));
      });
  };

  return (
    <div className="pet-bubble pet-talk" role="dialog" aria-label={t("pet.chat.title", { name })}>
      <button className="pet-close" type="button" aria-label={t("pet.dismiss")} onClick={onClose}>
        ×
      </button>
      {waiting && <p className="muted">{t("pet.chat.thinking", { name })}</p>}
      {reply && (
        <>
          <p>
            <RichInline text={reply.body} />
          </p>
          {reply.href && (
            <div className="card-row">
              <a className="button" {...open(reply.href)}>
                {t("pet.chat.open")}
              </a>
            </div>
          )}
        </>
      )}
      {error && (
        <p className="pet-wrong" role="alert">
          {error}
        </p>
      )}
      <form
        className="pet-talk-form"
        onSubmit={(e) => {
          e.preventDefault();
          send(text);
        }}
      >
        <input
          ref={input}
          className="input"
          value={text}
          maxLength={500}
          placeholder={t("pet.chat.placeholder", { name })}
          aria-label={t("pet.chat.placeholder", { name })}
          onChange={(e) => setText(e.target.value)}
          disabled={waiting}
        />
        <button className="button" type="submit" disabled={waiting || !text.trim()}>
          {t("pet.chat.send")}
        </button>
      </form>
      {!waiting && !reply && (
        <button className="button pet-talk-report" type="button" onClick={() => send(t("pet.chat.reportAsk"))}>
          {t("pet.chat.report")}
        </button>
      )}
    </div>
  );
}

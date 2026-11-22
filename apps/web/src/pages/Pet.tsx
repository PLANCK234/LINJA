import { useEffect, useRef, useState } from "react";
import { api, type PetLine, type PetState } from "../api";
import { PetCat, type CatMicro, type CatPose, type CatZone } from "../components/PetCat";
import { PetCoco } from "../components/PetCoco";
import { Rich, RichInline } from "../components/Rich";
import { t } from "../i18n";
import { useData } from "../useData";

/* The desktop pet window (loaded by the shell). What the pet shows and says is decided
 * by the backend (/api/pet, /api/pet/line; ARCHITECTURE §14); this page only turns it
 * into 墨团's poses, small actions and bubbles (DESIGN §6). */

/** In the desktop shell, links ask the shell to open the Dashboard (linja://open/...);
 * the shell intercepts that navigation, so the pet page needs no IPC permissions. */
function openHref(hashHref: string): { href: string; target?: string } {
  const route = hashHref.replace(/^#/, "") || "/";
  if (document.documentElement.classList.contains("in-shell")) return { href: `linja://open${route}` };
  return { href: `#${route}`, target: "linja-dashboard" };
}

const SLEEPY_AFTER_MS = 15 * 60_000;
const IDLE_ACTIONS: CatMicro[] = ["ear", "wag", "look", "yawn", "stretch"];
const between = (lo: number, hi: number) => lo + Math.random() * (hi - lo);

function poseFor(state: PetState["state"], working: "write" | "read"): CatPose {
  switch (state) {
    case "working":
      return working;
    case "new_assignment":
    case "needs_you":
      return "paper";
    case "deadline":
      return "watch";
    case "done":
      return "hop";
    case "submission":
      return "question";
    default:
      return "idle";
  }
}

type Answered = { correct: boolean; answer: string; explanation: string; kind: string };

export function PetPage() {
  const focus = new URLSearchParams(window.location.hash.split("?")[1] ?? "").get("focus") === "1";
  const { data } = useData(() => api.pet(focus), [focus]);
  const [hidden, setHidden] = useState(false);
  const [line, setLine] = useState<PetLine | null>(null);
  const [answered, setAnswered] = useState<Answered | null>(null);
  const [micro, setMicro] = useState<CatMicro>(null);
  const [zone, setZone] = useState<CatZone | null>(null);
  const [look, setLook] = useState({ x: 0, y: 0 });
  const [greet, setGreet] = useState(false);
  const [working, setWorking] = useState<"write" | "read">("write");
  const [lastTouch, setLastTouch] = useState(Date.now());
  const [now, setNow] = useState(Date.now());
  const lastWave = useRef(0);
  const figure = useRef<HTMLAnchorElement>(null);
  const bubbleKey = data?.bubble?.text ?? "";

  // State bubbles: ordinary ones fold after 8 s; "needs you" and urgent ones stay.
  useEffect(() => {
    setHidden(false);
    if (data?.bubble && !data.bubble.sticky) {
      const timer = window.setTimeout(() => setHidden(true), 8000);
      return () => window.clearTimeout(timer);
    }
    return undefined;
  }, [bubbleKey, data?.bubble]);

  // Blinking, and every 20-40 s one small action (DESIGN §6 待机).
  useEffect(() => {
    let alive = true;
    let timer = 0;
    const blink = () => {
      if (!alive) return;
      setMicro((m) => m ?? "blink");
      window.setTimeout(() => setMicro((m) => (m === "blink" ? null : m)), 380);
      timer = window.setTimeout(blink, between(3500, 7000));
    };
    timer = window.setTimeout(blink, 2500);
    let actTimer = 0;
    const act = () => {
      if (!alive) return;
      const pick = IDLE_ACTIONS[Math.floor(Math.random() * IDLE_ACTIONS.length)] ?? "wag";
      setMicro(pick);
      window.setTimeout(() => setMicro((m) => (m === pick ? null : m)), 1800);
      actTimer = window.setTimeout(act, between(20_000, 40_000));
    };
    actTimer = window.setTimeout(act, between(8000, 15_000));
    const clock = window.setInterval(() => setNow(Date.now()), 30_000);
    return () => {
      alive = false;
      window.clearTimeout(timer);
      window.clearTimeout(actTimer);
      window.clearInterval(clock);
    };
  }, []);

  // While working: writing, now and then turning a page.
  useEffect(() => {
    if (data?.state !== "working") return undefined;
    const timer = window.setInterval(() => setWorking((w) => (w === "write" ? "read" : "write")), 20_000);
    return () => window.clearInterval(timer);
  }, [data?.state]);

  // Talking at the pace the student chose; the backend decides whether and what.
  const every = data?.talk_every_s ?? 0;
  useEffect(() => {
    if (!every) return undefined;
    let timer = 0;
    const ask = () => {
      api
        .petLine(focus)
        .then((l) => {
          if (l) {
            setAnswered(null);
            setLine(l);
          }
        })
        .catch(() => undefined)
        .finally(() => {
          timer = window.setTimeout(ask, every * 1000);
        });
    };
    timer = window.setTimeout(ask, Math.min(90_000, every * 1000));
    return () => window.clearTimeout(timer);
  }, [every, focus]);

  // A tip or reminder folds after 8 s; a quiz stays until answered, then folds 8 s later.
  useEffect(() => {
    if (!line || (line.quiz && !answered)) return undefined;
    const timer = window.setTimeout(() => {
      setLine(null);
      setAnswered(null);
    }, answered ? 9000 : 8000);
    return () => window.clearTimeout(timer);
  }, [line, answered]);

  // The eyes follow the mouse while it is over the window.
  useEffect(() => {
    const onMove = (e: PointerEvent) => {
      const box = figure.current?.getBoundingClientRect();
      if (!box) return;
      const cx = box.left + box.width / 2;
      const cy = box.top + box.height * 0.5;
      setLook({ x: (e.clientX - cx) / (box.width / 2), y: (e.clientY - cy) / (box.height / 2) });
    };
    window.addEventListener("pointermove", onMove);
    return () => window.removeEventListener("pointermove", onMove);
  }, []);

  // Press-and-move drags the pet in the shell (linja://drag); a plain click opens the Dashboard.
  const press = useRef<{ x: number; y: number; dragged: boolean } | null>(null);
  const inShell = document.documentElement.classList.contains("in-shell");
  const onPointerDown = (e: React.PointerEvent) => {
    if (inShell && e.button === 0) press.current = { x: e.clientX, y: e.clientY, dragged: false };
  };
  const onPointerMove = (e: React.PointerEvent) => {
    const p = press.current;
    if (!p || p.dragged || (e.buttons & 1) === 0) return;
    if (Math.hypot(e.clientX - p.x, e.clientY - p.y) > 4) {
      p.dragged = true;
      window.location.href = "linja://drag";
    }
  };
  const onClick = (e: React.MouseEvent) => {
    if (press.current?.dragged) e.preventDefault(); // the gesture was a drag, not a click
    press.current = null;
  };
  const onEnter = () => {
    setLastTouch(Date.now());
    if (Date.now() - lastWave.current > 60_000) {
      lastWave.current = Date.now();
      setGreet(true);
      window.setTimeout(() => setGreet(false), 2200);
    }
  };

  const answer = (choice: string) => {
    if (!line?.quiz || answered) return;
    api
      .petQuiz(line.quiz.question_id, choice)
      .then(setAnswered)
      .catch(() => setLine(null));
  };
  const quiet = () => {
    void api.petQuiet().catch(() => undefined);
    setLine(null);
  };

  if (!data) return null;
  const hour = new Date(now).getHours();
  const showState = Boolean(data.bubble && !hidden);
  const sleepy = data.state === "idle" && !showState && !line && (hour >= 23 || hour < 7 || now - lastTouch > SLEEPY_AFTER_MS);
  let pose: CatPose = poseFor(data.state, working);
  if (pose === "idle" && sleepy && !zone) pose = "sleep";
  if (pose === "idle" && line) pose = line.quiz ? (answered ? (answered.correct ? "hop" : "question") : "think") : "wave";
  if (pose === "idle" && greet) pose = "wave";

  return (
    <div className="pet" onPointerEnter={onEnter}>
      {showState && data.bubble ? (
        <div className="pet-bubble" role="status">
          <p>{data.bubble.text}</p>
          <div className="card-row">
            {data.bubble.actions.slice(0, 2).map((a) => (
              <a key={a.href} className="button" {...openHref(a.href)}>
                {a.label}
              </a>
            ))}
            <button className="button" type="button" onClick={() => setHidden(true)}>
              {t("pet.dismiss")}
            </button>
          </div>
        </div>
      ) : (
        line && <LineBubble line={line} answered={answered} onAnswer={answer} onQuiet={quiet} onClose={() => setLine(null)} />
      )}
      <a
        ref={figure}
        className={`pet-figure pet-${data.state}${data.urgent ? " pet-urgent" : ""}`}
        {...openHref(data.target)}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onClick={onClick}
        draggable={false}
        aria-label={t(`pet.state.${data.state}`)}
      >
        <Figure
          character={data.character}
          pose={pose}
          micro={micro}
          zone={zone}
          look={look}
          onZone={(z) => {
            setZone(z);
            setLastTouch(Date.now());
          }}
        />
      </a>
    </div>
  );
}

function LineBubble({
  line,
  answered,
  onAnswer,
  onQuiet,
  onClose,
}: {
  line: PetLine;
  answered: Answered | null;
  onAnswer: (choice: string) => void;
  onQuiet: () => void;
  onClose: () => void;
}) {
  const quiz = line.quiz;
  // A question longer than the bubble opens to the whole pet window (owner, 2026-11-22:
  // a cut-off question cannot be answered).
  const [wide, setWide] = useState(false);
  return (
    <div className={`pet-bubble pet-line pet-line-${line.kind}${wide ? " is-wide" : ""}`} role="status">
      <button className="pet-close" type="button" aria-label={t("pet.dismiss")} onClick={onClose}>
        ×
      </button>
      {quiz && (
        <button
          className="pet-expand"
          type="button"
          aria-label={t(wide ? "pet.quiz.collapse" : "pet.quiz.expand")}
          title={t(wide ? "pet.quiz.collapse" : "pet.quiz.expand")}
          aria-expanded={wide}
          onClick={() => setWide((w) => !w)}
        >
          <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
            <path d="M3 3.5h10a1 1 0 0 1 1 1v5.5a1 1 0 0 1-1 1H8l-3 2.5V11H3a1 1 0 0 1-1-1V4.5a1 1 0 0 1 1-1Z" />
          </svg>
        </button>
      )}
      {quiz ? (
        <>
          <span className="muted small">
            <RichInline text={line.text} />
          </span>
          <QuizStem text={quiz.stem} wide={wide} onOpen={() => setWide(true)} />
          {answered ? (
            <p className={answered.correct ? "pet-right" : "pet-wrong"}>
              {answered.correct
                ? t("pet.quiz.right")
                : t("pet.quiz.wrong", { answer: answered.kind === "true_false" ? t(`practice.tf.${answered.answer}`) : answered.answer })}
            </p>
          ) : (
            <div className={quiz.kind === "true_false" ? "card-row" : "pet-options"}>
              {quiz.options.map((o, i) => (
                <button key={o} className="button" type="button" onClick={() => onAnswer(o)}>
                  {quiz.kind === "true_false" ? t(`practice.tf.${o}`) : `${i + 1}. ${o}`}
                </button>
              ))}
            </div>
          )}
        </>
      ) : (
        <>
          <p>
            <RichInline text={line.text} />
          </p>
          <div className="card-row">
            {line.actions.slice(0, 1).map((a) => (
              <a key={a.href} className="button" {...openHref(a.href)}>
                {a.label}
              </a>
            ))}
            <button className="button" type="button" onClick={onQuiet}>
              {t("pet.quiet")}
            </button>
          </div>
        </>
      )}
    </div>
  );
}

/** 墨团 or 可可 (DESIGN §6): the same poses and zones, drawn differently. */
function Figure({ character, ...props }: { character: "mochi" | "coco" } & Parameters<typeof PetCat>[0]) {
  return character === "coco" ? <PetCoco {...props} /> : <PetCat {...props} />;
}

/** The question in the bubble. When it does not fit, it fades out and a click opens the
 * whole question (the expand button does the same). */
function QuizStem({ text, wide, onOpen }: { text: string; wide: boolean; onOpen: () => void }) {
  const ref = useRef<HTMLDivElement>(null);
  const [clipped, setClipped] = useState(false);
  useEffect(() => {
    const el = ref.current;
    setClipped(!wide && !!el && el.scrollHeight > el.clientHeight + 1);
  }, [text, wide]);
  return (
    <div
      ref={ref}
      className={`pet-stem${clipped ? " is-clipped" : ""}`}
      onClick={clipped ? onOpen : undefined}
      title={clipped ? t("pet.quiz.expand") : undefined}
    >
      <Rich text={text} />
    </div>
  );
}

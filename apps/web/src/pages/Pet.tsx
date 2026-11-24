import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { api, type PetLine, type PetState } from "../api";
import { PetGirl, type PetMicro, type PetPose, type PetZone } from "../components/PetGirl";
import { asMath, Rich, RichInline } from "../components/Rich";
import { t } from "../i18n";
import { playSound, unlockSound, type PetSound } from "../petSound";
import { useData } from "../useData";
import { questionShown } from "../question";

/* The desktop pet window (loaded by the shell). What the pet shows and says is decided
 * by the backend (/api/pet, /api/pet/line; ARCHITECTURE §14); this page only turns it
 * into 莓莓's or 汐汐's poses, small actions, reactions, sounds and bubbles (DESIGN §6). */

/** In the desktop shell, links ask the shell to open the Dashboard (linja://open/...);
 * the shell intercepts that navigation, so the pet page needs no IPC permissions. */
function openHref(hashHref: string): { href: string; target?: string } {
  const route = hashHref.replace(/^#/, "") || "/";
  if (document.documentElement.classList.contains("in-shell")) return { href: `linja://open${route}` };
  return { href: `#${route}`, target: "linja-dashboard" };
}

const SLEEPY_AFTER_MS = 15 * 60_000;
const IDLE_ACTIONS: PetMicro[] = ["look", "sway", "tilt", "hum", "yawn", "stretch", "special", "special", "wave", "jump", "spin", "dance"];
const ACTION_MS: Partial<Record<string, number>> = { spin: 1200, jump: 900, dance: 4500, wave: 2400 };
const PAT_AFTER_MS = 700; // DESIGN §6: holding the hat this long is a pat
const DOUBLE_CLICK_MS = 260;
const POKE_REACTIONS: PetPose[] = ["coy", "hop", "pout", "shy"];
const VOLUMES = [20, 40, 60, 80, 100] as const;
const between = (lo: number, hi: number) => lo + Math.random() * (hi - lo);
const pick = <T,>(list: readonly T[]): T => list[Math.floor(Math.random() * list.length)] as T;

function poseFor(state: PetState["state"], working: "write" | "read"): PetPose {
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
type Press = { x: number; y: number; dragged: boolean; head: boolean; patted: boolean; timer: number };

export function PetPage() {
  const focus = new URLSearchParams(window.location.hash.split("?")[1] ?? "").get("focus") === "1";
  const { data, reload } = useData(() => api.pet(focus), [focus]);
  const [hidden, setHidden] = useState(false);
  const [line, setLine] = useState<PetLine | null>(null);
  const [answered, setAnswered] = useState<Answered | null>(null);
  const [micro, setMicro] = useState<PetMicro>(null);
  const [zone, setZone] = useState<PetZone | null>(null);
  const [look, setLook] = useState({ x: 0, y: 0 });
  const [greet, setGreet] = useState(false);
  const [working, setWorking] = useState<"write" | "read">("write");
  const [lastTouch, setLastTouch] = useState(Date.now());
  const [now, setNow] = useState(Date.now());
  const [reaction, setReaction] = useState<PetPose | null>(null);
  const [patting, setPatting] = useState(false);
  const [badge, setBadge] = useState<"sound-on" | "sound-off" | null>(null);
  const [menu, setMenu] = useState<{ x: number; y: number } | null>(null);
  const [soundOn, setSoundOn] = useState<boolean | null>(null); // until the backend agrees
  const lastWave = useRef(0);
  const figure = useRef<HTMLAnchorElement>(null);
  const press = useRef<Press | null>(null);
  const clickTimer = useRef(0);
  const reactionTimer = useRef(0);
  const pokes = useRef<number[]>([]);
  const prevState = useRef<PetState["state"] | null>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const bubbleKey = data?.bubble?.text ?? "";
  const sound = soundOn ?? data?.sound ?? false;
  const volume = data?.volume ?? 60;

  const play = (kind: PetSound) => {
    if (sound) playSound(kind, volume);
  };
  const react = (pose: PetPose, ms = 1600) => {
    window.clearTimeout(reactionTimer.current);
    setReaction(pose);
    setLastTouch(Date.now());
    reactionTimer.current = window.setTimeout(() => setReaction(null), ms);
  };

  useEffect(() => {
    setSoundOn(null);
  }, [data?.sound]);

  // State bubbles: ordinary ones fold after 8 s; "needs you" and urgent ones stay.
  useEffect(() => {
    setHidden(false);
    if (data?.bubble && !data.bubble.sticky) {
      const timer = window.setTimeout(() => setHidden(true), 8000);
      return () => window.clearTimeout(timer);
    }
    return undefined;
  }, [bubbleKey, data?.bubble]);

  // A finished assignment: one jump with confetti and the celebration sound (DESIGN §6 已完成).
  useEffect(() => {
    if (!data) return;
    if (prevState.current !== null && prevState.current !== "done" && data.state === "done") {
      react("cheer", 2200);
      play("cheer");
    }
    prevState.current = data.state;
  }, [data?.state]); // only on a change of state: re-running on the settings would cheer again

  // Blinking, and every 20-40 s one small action, a different one each time (DESIGN §6 待机).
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
    let last: PetMicro = null;
    const act = () => {
      if (!alive) return;
      let next = pick(IDLE_ACTIONS);
      if (next === last) next = pick(IDLE_ACTIONS);
      last = next;
      setMicro(next);
      window.setTimeout(() => setMicro((m) => (m === next ? null : m)), ACTION_MS[next ?? ""] ?? 2000);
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

  // The eyes and the 2.5D layers follow the mouse while it is over the window.
  useEffect(() => {
    let frame = 0;
    const onMove = (e: PointerEvent) => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const box = figure.current?.getBoundingClientRect();
        if (!box) return;
        const cx = box.left + box.width / 2;
        const cy = box.top + box.height * 0.5;
        setLook({ x: (e.clientX - cx) / (box.width / 2), y: (e.clientY - cy) / (box.height / 2) });
      });
    };
    window.addEventListener("pointermove", onMove);
    return () => {
      window.removeEventListener("pointermove", onMove);
      cancelAnimationFrame(frame);
    };
  }, []);

  // The menu stays inside the small pet window: moved back once its size is known.
  useLayoutEffect(() => {
    const el = menuRef.current;
    if (!menu || !el) return;
    const x = Math.max(4, Math.min(menu.x, window.innerWidth - el.offsetWidth - 4));
    const y = Math.max(4, Math.min(menu.y, window.innerHeight - el.offsetHeight - 4));
    if (x !== menu.x || y !== menu.y) setMenu({ x, y });
  }, [menu]);

  // The menu closes on Escape or a press anywhere outside it.
  useEffect(() => {
    if (!menu) return undefined;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setMenu(null);
    const onDown = (e: PointerEvent) => {
      if (!(e.target as Element).closest(".context-menu")) setMenu(null);
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("pointerdown", onDown);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("pointerdown", onDown);
    };
  }, [menu]);

  const poke = () => {
    const at = Date.now();
    pokes.current = [...pokes.current.filter((p) => at - p < 3000), at];
    // Poked over and over: she puffs up her cheeks (DESIGN §6 鼠标互动).
    react(pokes.current.length >= 4 ? "pout" : pick(POKE_REACTIONS));
    play("poke");
  };

  const toggleSound = () => {
    const next = !sound;
    setSoundOn(next);
    if (next) playSound("toggle", volume);
    setBadge(next ? "sound-on" : "sound-off");
    window.setTimeout(() => setBadge(null), 1400);
    void api
      .updateSettings({ "pet.sound": next })
      .then(reload)
      .catch(() => setSoundOn(null));
  };

  const saveAndReload = (changes: Record<string, unknown>) => {
    void api
      .updateSettings(changes)
      .then(reload)
      .catch(() => undefined);
  };

  // Gestures on the figure (DESIGN §6 鼠标互动): press-and-move drags (in the shell);
  // on the hat, a click pokes, a double click mutes, holding pats; elsewhere a click opens
  // the Dashboard.
  const inShell = document.documentElement.classList.contains("in-shell");
  const onPointerDown = (e: React.PointerEvent) => {
    unlockSound();
    if (e.button !== 0) return;
    const head = Boolean((e.target as Element).closest('[data-zone="head"]'));
    const p: Press = { x: e.clientX, y: e.clientY, dragged: false, head, patted: false, timer: 0 };
    if (head)
      p.timer = window.setTimeout(() => {
        p.patted = true;
        setPatting(true);
        setLastTouch(Date.now());
        play("pat");
      }, PAT_AFTER_MS);
    press.current = p;
  };
  const onPointerMove = (e: React.PointerEvent) => {
    const p = press.current;
    if (!p || p.dragged || p.patted || (e.buttons & 1) === 0) return;
    if (Math.hypot(e.clientX - p.x, e.clientY - p.y) > 4) {
      p.dragged = true;
      window.clearTimeout(p.timer);
      if (inShell) window.location.href = "linja://drag";
    }
  };
  const endPress = () => {
    const p = press.current;
    if (!p) return;
    window.clearTimeout(p.timer);
    if (p.patted) window.setTimeout(() => setPatting(false), 500);
  };
  const onClick = (e: React.MouseEvent) => {
    const p = press.current;
    press.current = null;
    if (p?.dragged || p?.patted) {
      e.preventDefault(); // the gesture was a drag or a pat, not a click
      return;
    }
    if (!p?.head) return; // the body: the link opens the Dashboard
    e.preventDefault();
    if (clickTimer.current) {
      window.clearTimeout(clickTimer.current);
      clickTimer.current = 0;
      toggleSound();
      return;
    }
    clickTimer.current = window.setTimeout(() => {
      clickTimer.current = 0;
      poke();
    }, DOUBLE_CLICK_MS);
  };
  const onEnter = () => {
    setLastTouch(Date.now());
    if (Date.now() - lastWave.current > 60_000) {
      lastWave.current = Date.now();
      setGreet(true);
      window.setTimeout(() => setGreet(false), 2200);
    }
  };
  const onContextMenu = (e: React.MouseEvent) => {
    e.preventDefault();
    unlockSound();
    setMenu({ x: e.clientX, y: e.clientY });
  };

  const answer = (choice: string) => {
    if (!line?.quiz || answered) return;
    api
      .petQuiz(line.quiz.question_id, choice)
      .then((a) => {
        setAnswered(a);
        react(a.correct ? "cheer" : "pout", a.correct ? 2200 : 1800);
        play(a.correct ? "right" : "wrong");
      })
      .catch(() => setLine(null));
  };
  const quiet = () => {
    void api
      .petQuiet()
      .then(reload)
      .catch(() => undefined);
    setLine(null);
  };

  if (!data) return null;
  const hour = new Date(now).getHours();
  const showState = Boolean(data.bubble && !hidden);
  const sleepy = data.state === "idle" && !showState && !line && (hour >= 23 || hour < 7 || now - lastTouch > SLEEPY_AFTER_MS);
  let pose: PetPose = poseFor(data.state, working);
  if (pose === "idle" && sleepy && !zone) pose = "sleep";
  if (pose === "idle" && line) pose = line.quiz ? (answered ? (answered.correct ? "hop" : "question") : "think") : "wave";
  if (pose === "idle" && greet) pose = "wave";
  if (patting) pose = "pat";
  if (reaction) pose = reaction;
  const other = data.character === "berry" ? "tide" : "berry";

  return (
    <div className="pet" onPointerEnter={onEnter} onContextMenu={onContextMenu}>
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
        onPointerUp={endPress}
        onPointerCancel={endPress}
        onClick={onClick}
        draggable={false}
        aria-label={t(`pet.state.${data.state}`)}
      >
        <PetGirl
          character={data.character}
          pose={pose}
          micro={reaction || patting ? null : micro}
          zone={zone}
          look={look}
          badge={badge}
          onZone={(z) => {
            setZone(z);
            setLastTouch(Date.now());
          }}
        />
      </a>
      {menu && (
        <div ref={menuRef} className="context-menu" role="menu" style={{ left: menu.x, top: menu.y }}>
          <a className="context-item" role="menuitem" {...openHref(data.target)} onClick={() => setMenu(null)}>
            {t("pet.menu.open")}
          </a>
          <button
            className="context-item"
            type="button"
            role="menuitem"
            onClick={() => {
              setMenu(null);
              poke();
            }}
          >
            {t("pet.menu.poke")}
          </button>
          <button className="context-item has-gap" type="button" role="menuitem" onClick={toggleSound}>
            {t(sound ? "pet.menu.soundOff" : "pet.menu.soundOn")}
          </button>
          {sound && (
            <div className="segmented" role="radiogroup" aria-label={t("pet.menu.volume")}>
              {VOLUMES.map((v) => (
                <button
                  key={v}
                  type="button"
                  role="radio"
                  aria-checked={volume === v}
                  onClick={() => {
                    playSound("toggle", v);
                    saveAndReload({ "pet.volume": v });
                  }}
                >
                  {v}
                </button>
              ))}
            </div>
          )}
          <button
            className="context-item"
            type="button"
            role="menuitem"
            onClick={() => {
              setMenu(null);
              quiet();
            }}
          >
            {t("pet.menu.quiet")}
          </button>
          <button
            className="context-item has-gap"
            type="button"
            role="menuitem"
            onClick={() => {
              setMenu(null);
              saveAndReload({ "pet.character": other });
            }}
          >
            {t("pet.menu.switchTo", { name: t(`petSettings.character.${other}`) })}
          </button>
        </div>
      )}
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
  const shown = quiz ? questionShown(quiz) : null;
  const label = (o: string) => shown?.shownOptions[quiz?.options.indexOf(o) ?? -1] ?? o;
  // A question longer than the bubble opens in a window of a readable size (owner,
  // 2026-11-22/23: a cut-off question cannot be answered, and the pet window is too small).
  const openQuiz = () => {
    if (!quiz) return;
    if (document.documentElement.classList.contains("in-shell")) window.location.href = `linja://window/pet-quiz/${quiz.question_id}`;
    else window.open(`#/pet-quiz/${quiz.question_id}`, "linja-quiz", "width=720,height=600");
    onClose(); // answered over there; the bubble would only repeat it
  };
  return (
    <div className={`pet-bubble pet-line pet-line-${line.kind}`} role="status">
      <button className="pet-close" type="button" aria-label={t("pet.dismiss")} onClick={onClose}>
        ×
      </button>
      {quiz && (
        <button
          className="pet-expand"
          type="button"
          aria-label={t("pet.quiz.expand")}
          title={t("pet.quiz.expand")}
          onClick={openQuiz}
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
          <QuizStem text={shown?.stem ?? quiz.stem} onOpen={openQuiz} />
          {answered ? (
            <p className={answered.correct ? "pet-right" : "pet-wrong"}>
              {answered.correct
                ? t("pet.quiz.right")
                : <RichInline text={t("pet.quiz.wrong", { answer: answered.kind === "true_false" ? t(`practice.tf.${answered.answer}`) : asMath(label(answered.answer)) })} />}
            </p>
          ) : (
            <div className={quiz.kind === "true_false" ? "card-row" : "pet-options"}>
              {quiz.options.map((o, i) => (
                <button key={o} className="button" type="button" onClick={() => onAnswer(o)}>
                  {quiz.kind === "true_false" ? t(`practice.tf.${o}`) : <RichInline text={`${i + 1}. ${label(o)}`} />}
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

/** The question in the bubble. When it does not fit, it fades out and a click opens the
 * whole question in the quiz window (the expand button does the same). */
function QuizStem({ text, onOpen }: { text: string; onOpen: () => void }) {
  const ref = useRef<HTMLDivElement>(null);
  const [clipped, setClipped] = useState(false);
  useEffect(() => {
    const el = ref.current;
    setClipped(!!el && el.scrollHeight > el.clientHeight + 1);
  }, [text]);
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

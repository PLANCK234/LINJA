import { useCallback, useEffect, useRef, useState } from "react";
import { api, type PetInteraction, type PetLine, type PetMoment, type PetState } from "../api";
import { PetBody } from "../components/PetBody";
import type { PetZone } from "../components/PetGirl";
import { PetMenu } from "../components/PetMenu";
import { PetTalk } from "../components/PetTalk";
import { asMath, Rich, RichInline } from "../components/Rich";
import { Spirit } from "../components/Spirit";
import { t } from "../i18n";
import { Gestures, judge, THROWS, Wheel, type Throw } from "../petGestures";
import { contextOf, useBlink, useSeen, type Act } from "../petActor";
import { TEMPER, type PetId } from "../petKinds";
import { canPlay, foremost, Life, motionsAt, Presence } from "../petLife";
import { motion as motionOf, motionsOf, type MotionId } from "../petMotions";
import { playBeat, playSound, setVoice, unlockSound, type PetSound } from "../petSound";
import { useData } from "../useData";
import { useSwap } from "../petSwap";
import { questionShown } from "../question";

/* The desktop pet window (loaded by the shell). What the pet shows and says is decided
 * by the backend (/api/pet, /api/pet/line; ARCHITECTURE §14); this page only turns it
 * into 莓莓's or 汐汐's motions, reactions, sounds and bubbles (DESIGN §6). */

/** In the desktop shell, links ask the shell to open the Dashboard (linja://open/...);
 * the shell intercepts that navigation, so the pet page needs no IPC permissions. */
function openHref(hashHref: string): { href: string; target?: string } {
  const route = hashHref.replace(/^#/, "") || "/";
  if (document.documentElement.classList.contains("in-shell")) return { href: `linja://open${route}` };
  return { href: `#${route}`, target: "linja-dashboard" };
}

const SLEEPY_AFTER_MS = 15 * 60_000;
const PAT_AFTER_MS = 700; // DESIGN §6: holding the hat this long is a pat
const DOUBLE_CLICK_MS = 280;
/** How far something of hers can be pulled, in her own units; a cheek gives little. */
const PULL_FAR: Partial<Record<PetZone, number>> = { hair: 62, ear: 40, face: 20 };
/** A drag may rest this long with the button held; the page cannot see the release. */
const DRAG_REST_MS = 4000;
const DRAG_OVER_MS = 170; // no more movement for this long: she has been put down
const between = (lo: number, hi: number) => lo + Math.random() * (hi - lo);
const pick = <T,>(list: readonly T[]): T => list[Math.floor(Math.random() * list.length)] as T;

const SAY_MS = 7000;
/** How long she shows what the assignments ask for, and how often again: a TODO of three weeks
 * must not make a statue of her. A deadline and a submission stay. */
const SHOW_MS = 30_000;
const SHOW_AGAIN_MS = 4 * 60_000;
/** Moments with a word to go with them; the others are only answered with a motion. */
const SAID = new Set([
  "hello", "reunion", "new_day", "level_up", "spirit_friend", "spirit_master", "quest_done", "streak", "fed", "new_wear", "battle_lost", "practice_finished",
  "weekly_pack", "sitting", "back", "run_failed", "evolve", "unlock_ready",
]); // prettier-ignore
/** How long growing into the next form takes on screen (DESIGN 五只桌宠与形态 进化). */
const EVOLVE_MS = 2400;
const SOUNDS: Record<string, PetSound> = { evolve: "cheer", level_up: "cheer", spirit_friend: "win", spirit_master: "cheer", quest_done: "right", streak: "clap", hello: "hello", reunion: "hello", fed: "pop" };
const CLICKED: Record<PetZone, { motion: MotionId; sound: PetSound }> = {
  head: { motion: "coy", sound: "poke" },
  ear: { motion: "earflick", sound: "pop" },
  face: { motion: "pinch", sound: "giggle" },
  hand: { motion: "highfive", sound: "clap" },
  belly: { motion: "tickle", sound: "giggle" },
  skirt: { motion: "skirt", sound: "pop" },
  foot: { motion: "foot", sound: "boing" },
  hair: { motion: "hairsway", sound: "pop" },
};
const HOVERED: Partial<Record<PetZone, MotionId>> = { head: "adore", face: "blushing", ear: "attention", hair: "hairsway", hand: "attention", belly: "attention", skirt: "attention", foot: "attention" };

function motionFor(state: PetState["state"], working: "write" | "read"): MotionId | null {
  switch (state) {
    case "working":
      return working;
    case "new_assignment":
    case "needs_you":
      return "paper";
    case "deadline":
      return "watch";
    case "submission":
      return "question";
    case "done":
      return "attention";
    default:
      return null;
  }
}

type Answered = { correct: boolean; answer: string; explanation: string; kind: string };
type Press = { x: number; y: number; zone: PetZone | null; mode: "press" | "drag" | "pull" | "pat"; timer: number; pointer: number };
type Game = { stage: "choose" } | { stage: "shown"; mine: Throw; hers: Throw };
/** What the shell tells the page (ARCHITECTURE §14). */
type ShellEvent = { cursor?: [number, number]; moved?: [number, number] };

export function PetPage() {
  const focus = new URLSearchParams(window.location.hash.split("?")[1] ?? "").get("focus") === "1";
  const lastEvent = useRef(-1);
  const { data, reload } = useData(() => api.pet(focus, lastEvent.current), [focus]);
  const [hidden, setHidden] = useState(false);
  const [line, setLine] = useState<PetLine | null>(null);
  const [answered, setAnswered] = useState<Answered | null>(null);
  const [act, setAct] = useState<Act | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const blink = useBlink();
  const [zone, setZone] = useState<PetZone | null>(null);
  const [working, setWorking] = useState<"write" | "read">("write");
  const [lastTouch, setLastTouch] = useState(Date.now());
  const [now, setNow] = useState(Date.now());
  const [holding, setHolding] = useState<"pat" | "dangle" | null>(null);
  const [party, setParty] = useState(false);
  const [game, setGame] = useState<Game | null>(null);
  const [badge, setBadge] = useState<"sound-on" | "sound-off" | null>(null);
  const [menu, setMenu] = useState<{ x: number; y: number } | null>(null);
  const [talking, setTalking] = useState(false);
  const [evolving, setEvolving] = useState(false);
  const [soundOn, setSoundOn] = useState<boolean | null>(null); // until the backend agrees
  const lastWave = useRef(0);
  const figure = useRef<HTMLDivElement>(null);
  const press = useRef<Press | null>(null);
  const clicks = useRef<{ at: number; timer: number }>({ at: 0, timer: 0 });
  const actTimer = useRef(0);
  const take = useRef(0);
  const pokes = useRef<number[]>([]);
  const prevState = useRef<PetState["state"] | null>(null);
  const since = useRef(Date.now());
  const stopBeat = useRef<() => void>(() => undefined);
  const live = useRef<{ look: { x: number; y: number }; drag: { x: number; y: number }; pull: { x: number; y: number; dx: number; dy: number } | null }>({
    look: { x: 0, y: 0 },
    drag: { x: 0, y: 0 },
    pull: null,
  });
  const bubbleKey = data?.bubble?.text ?? "";
  const sound = soundOn ?? data?.sound ?? false;
  const volume = data?.volume ?? 60;
  const heard = useRef({ sound, volume });
  heard.current = { sound, volume };
  const growth = useRef(data?.growth);
  growth.current = data?.growth;
  const hush = focus || (data?.quiet ?? false);
  // Another pet comes out: the one going leaves first (DESIGN 五只桌宠与形态, 2026-11-27).
  const look = useSwap({ pet: data?.character ?? "berry", growth: data?.growth }, data?.character ?? "berry");
  const who = useRef<{ character: PetId; hush: boolean; talks: boolean }>({ character: "berry", hush: false, talks: false });
  who.current = { character: data?.character ?? "berry", hush, talks: (data?.talk_every_s ?? 0) > 0 && !hush };
  const life = useRef(new Life());
  const presence = useRef(new Presence());
  const waiting = useRef<PetMoment[]>([]);
  const seen = useSeen(data?.growth.motions);
  const around = useCallback(() => contextOf(growth.current, who.current.character, who.current.hush), []);

  const interact = useCallback(
    (action: PetInteraction) => {
      // Not recorded this time is no reason to bother anyone: she has reacted already.
      if (!focus) api.petInteract(action).catch(() => undefined);
    },
    [focus],
  );

  const play = useCallback((kind: PetSound) => {
    if (heard.current.sound) playSound(kind, heard.current.volume);
  }, []);

  const stop = useCallback(() => {
    window.clearTimeout(actTimer.current);
    stopBeat.current();
    stopBeat.current = () => undefined;
    setAct(null);
  }, []);

  /** Do one motion now, for its own length or ``ms``; dances bring their beat. */
  const perform = useCallback((id: MotionId, opts: { ms?: number; quiet?: boolean; touched?: boolean } = {}) => {
    if (growth.current && !canPlay(id, contextOf(growth.current, who.current.character))) return;
    const m = motionOf(id);
    life.current.did(id, new Date());
    seen(id);
    window.clearTimeout(actTimer.current);
    stopBeat.current();
    stopBeat.current = () => undefined;
    take.current += 1;
    setAct({ id, side: Math.random() < 0.5 ? 1 : -1, take: take.current });
    if (opts.touched !== false) setLastTouch(Date.now());
    if (m.bpm && !opts.quiet && heard.current.sound) stopBeat.current = playBeat(m.bpm, heard.current.volume, id.length + id.charCodeAt(0));
    actTimer.current = window.setTimeout(() => {
      stopBeat.current();
      stopBeat.current = () => undefined;
      setAct((a) => (a?.take === take.current ? null : a));
    }, opts.ms ?? (m.loop ? Math.min(m.secs, 4) : m.secs) * 1000);
  }, [seen]);

  /** The motion that answers something (petLife.ts). */
  const respond = useCallback(
    (cue: string, opts: { quiet?: boolean; touched?: boolean } = {}): MotionId | null => {
      const id = life.current.choose(cue, around());
      if (id) perform(id, opts);
      return id;
    },
    [around, perform],
  );
  const answerMoment = useCallback(
    (m: PetMoment) => {
      respond(`on:${m.moment}`, { touched: false });
      const sound_ = SOUNDS[m.moment];
      if (sound_ && !who.current.hush) play(sound_);
      if (m.moment === "evolve") {
        setEvolving(true);
        window.setTimeout(() => setEvolving(false), EVOLVE_MS);
      }
      if (!who.current.talks || !SAID.has(m.moment)) return;
      const learned = typeof m.learned === "string" && m.learned ? t(`pet.motion.${m.learned}`) : "";
      const key = m.moment === "level_up" && learned ? "pet.moment.level_up.learned" : `pet.moment.${m.moment}`;
      const form = t(`pet.form.${who.current.character}.${Number(m.form ?? 1)}`);
      setSaid(t(key, { form, name: t(`petSettings.character.${who.current.character}`), days: Number(m.days ?? 0), level: Number(m.level ?? 0), n: Number(m.n ?? 0), motion: learned }));
    },
    [play, respond],
  );
  useEffect(() => {
    if (!said) return undefined;
    const timer = window.setTimeout(() => setSaid(null), SAY_MS);
    return () => window.clearTimeout(timer);
  }, [said]);

  // What has happened since she last looked; the most important of it is answered, after
  // whatever she is doing.
  useEffect(() => {
    if (!data) return;
    const first = lastEvent.current < 0;
    const news = first ? [] : data.moments.filter((m) => m.id > lastEvent.current);
    lastEvent.current = Math.max(lastEvent.current, data.last);
    const m = foremost(news);
    if (m) waiting.current = [...waiting.current, m].slice(-3);
  }, [data]);
  const busy = useRef(false);
  useEffect(() => {
    const timer = window.setInterval(() => {
      if (busy.current || document.hidden) return;
      const m = waiting.current.shift();
      if (m) answerMoment(m);
    }, 400);
    return () => window.clearInterval(timer);
  }, [answerMoment]);

  // Meeting her: on opening, and after having been away (the backend counts it once a while).
  useEffect(() => {
    interact("meet");
    const timer = window.setInterval(() => {
      if (presence.current.satLong(Date.now()) && !who.current.hush) waiting.current.push({ id: 0, moment: "sitting" });
    }, 60_000);
    return () => window.clearInterval(timer);
  }, [interact]);
  const active = useCallback(() => {
    if (presence.current.moved(Date.now()) === "back") {
      interact("meet");
      waiting.current.push({ id: 0, moment: "back" });
    }
  }, [interact]);

  useEffect(() => {
    return () => stopBeat.current();
  }, []);
  useEffect(() => {
    setSoundOn(null);
  }, [data?.sound]);
  useEffect(() => {
    setVoice(TEMPER[data?.character ?? "berry"].pitch);
  }, [data?.character]);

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
      perform("cheer");
      play("cheer");
    }
    if (data.state === "submission" && prevState.current !== "submission" && prevState.current !== null) play("hello");
    if (prevState.current !== data.state) since.current = Date.now();
    prevState.current = data.state;
  }, [data?.state]); // only on a change of state: re-running on the settings would cheer again

  useEffect(() => {
    const clock = window.setInterval(() => setNow(Date.now()), 30_000);
    return () => window.clearInterval(clock);
  }, []);

  // Now and then something by herself, as she feels and as the hour is (petLife.ts).
  const idle = useRef(true);
  const character = data?.character ?? "berry";
  useEffect(() => {
    let timer = 0;
    const something = () => {
      if (idle.current && !document.hidden) {
        const own = life.current.idle(around());
        if (own) perform(own.id, { quiet: true, touched: false });
      }
      timer = window.setTimeout(something, life.current.pace(around()));
    };
    timer = window.setTimeout(something, between(6000, 12_000));
    return () => window.clearTimeout(timer);
  }, [around, perform]);

  // A dance party: one dance after another until she is clicked.
  useEffect(() => {
    if (!party) return undefined;
    let timer = 0;
    let last: MotionId | null = null;
    const next = () => {
      const available = motionsOf("dance").filter((id) => canPlay(id, around()));
      let id = pick(available);
      if (id === last) id = pick(available);
      last = id;
      perform(id);
      timer = window.setTimeout(next, motionOf(id).secs * 1000 + 60);
    };
    next();
    return () => {
      window.clearTimeout(timer);
      stop();
    };
  }, [party, around, perform, stop]);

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
            // Something the pet thought of by itself comes with its own motion (pet_talk.py).
            if (l.motion) respond(l.motion, { touched: false });
          }
        })
        .catch(() => undefined)
        .finally(() => {
          timer = window.setTimeout(ask, every * 1000);
        });
    };
    timer = window.setTimeout(ask, Math.min(90_000, every * 1000));
    return () => window.clearTimeout(timer);
  }, [every, focus, respond]);

  // A tip or reminder folds after 8 s; a quiz stays until answered, then folds 8 s later.
  useEffect(() => {
    if (!line || (line.quiz && !answered)) return undefined;
    const timer = window.setTimeout(() => {
      setLine(null);
      setAnswered(null);
    }, answered ? 9000 : 8000);
    return () => window.clearTimeout(timer);
  }, [line, answered]);

  // ---------------------------------------------------------------- the mouse

  const gestures = useRef(new Gestures());
  const wheel = useRef(new Wheel());
  const fromHer = (x: number, y: number): { x: number; y: number; w: number; h: number } | null => {
    const box = figure.current?.getBoundingClientRect();
    if (!box || !box.width) return null;
    return { x: x - (box.left + box.width / 2), y: y - (box.top + box.height * 0.42), w: box.width, h: box.height };
  };
  const lookAt = (x: number, y: number) => {
    const p = fromHer(x, y);
    // Far away she still looks there, but not further than her eyes go.
    if (p) live.current.look = { x: Math.max(-1.4, Math.min(1.4, p.x / (p.w * 0.6))), y: Math.max(-1.4, Math.min(1.4, p.y / (p.h * 0.6))) };
  };

  // What the shell knows and the page cannot: the mouse outside the window, the window moving.
  useEffect(() => {
    let speed = { x: 0, y: 0 };
    let shakes: number[] = [];
    let at_ = "";
    let lastDrag = 0;
    let lastMove = 0;
    let timer = 0;
    const settle = () => {
      live.current.drag = { x: 0, y: 0 };
      if (press.current?.mode === "drag") {
        press.current = null;
        lastDrag = performance.now();
      }
      setHolding((h) => {
        if (h === "dangle") {
          // Shaken to and fro on the way, she is dizzy; otherwise she lands.
          const late = performance.now() - 2500;
          if (shakes.filter((x) => x > late).length >= 5) respond("touch:shake");
          else perform("land");
          shakes = [];
          play("land");
        }
        return h === "dangle" ? null : h;
      });
    };
    const onShell = (e: ShellEvent) => {
      if (e.cursor) {
        if (at_ !== e.cursor.join()) active();
        at_ = e.cursor.join();
        lookAt(e.cursor[0], e.cursor[1]);
        const box = figure.current?.getBoundingClientRect();
        if (box && (e.cursor[0] < box.left || e.cursor[0] > box.right || e.cursor[1] < box.top || e.cursor[1] > box.bottom)) setZone(null);
      }
      const at = performance.now();
      if (e.moved && (press.current?.mode === "drag" || at - lastDrag < DRAG_REST_MS)) {
        if (press.current?.mode !== "drag") lastDrag = at;
        setHolding("dangle");
        if (Math.abs(e.moved[0]) > 6 && e.moved[0] * speed.x < 0) shakes = [...shakes, at].slice(-12);
        const dt = Math.max(8, Math.min(80, at - lastMove)) / 1000;
        lastMove = at;
        speed = { x: speed.x * 0.5 + (e.moved[0] / dt) * 0.5, y: speed.y * 0.5 + (e.moved[1] / dt) * 0.5 };
        live.current.drag = { x: Math.max(-900, Math.min(900, speed.x)), y: Math.max(-900, Math.min(900, speed.y)) };
        window.clearTimeout(timer);
        timer = window.setTimeout(settle, DRAG_OVER_MS);
      }
    };
    const w = window as unknown as { linjaPet?: (e: ShellEvent) => void };
    w.linjaPet = onShell;
    return () => {
      window.clearTimeout(timer);
      delete w.linjaPet;
    };
  }, [perform, play, respond, active]);

  useEffect(() => {
    const onMove = (e: PointerEvent) => {
      active();
      lookAt(e.clientX, e.clientY);
      const p = fromHer(e.clientX, e.clientY);
      if (!p || press.current) return;
      const rubbed = gestures.current.move(p.x, p.y, e.timeStamp);
      if (rubbed === "circle") {
        respond("touch:circle");
        play("giggle");
      } else if (rubbed === "rub") {
        const over = (e.target as Element | null)?.closest?.("[data-zone]")?.getAttribute("data-zone");
        if (over === "belly") {
          perform("tickle");
          play("giggle");
        } else if (over === "head" || over === "ear" || over === "face") {
          perform("pat", { ms: 2200 });
          play("pat");
          interact("pat");
        }
      }
    };
    const onLeave = () => {
      live.current.look = { x: 0, y: 0 };
      setZone(null);
    };
    window.addEventListener("pointermove", onMove);
    document.documentElement.addEventListener("pointerleave", onLeave);
    return () => {
      window.removeEventListener("pointermove", onMove);
      document.documentElement.removeEventListener("pointerleave", onLeave);
    };
  }, [active, interact, perform, play, respond]);

  // The shell lets clicks through everywhere else (DESIGN §6 不挡事).
  const inShell = document.documentElement.classList.contains("in-shell");
  const told = useRef("");
  useEffect(() => {
    if (!inShell) return undefined;
    const tell = () => {
      const boxes = [...document.querySelectorAll(".pet-figure, .pet-bubble, .context-menu")].map((el) => el.getBoundingClientRect());
      const r = boxes.slice(0, 16).map((b) => [b.left, b.top, b.width, b.height].map((v) => Math.round(v)).join(",")).join(";");
      if (r !== told.current) {
        told.current = r;
        window.location.href = `linja://pet/hit?r=${r}`;
      }
    };
    const timer = window.setInterval(tell, 250);
    tell();
    return () => window.clearInterval(timer);
  }, [inShell]);

  const poke = () => {
    const at = Date.now();
    pokes.current = [...pokes.current.filter((p) => at - p < 3000), at];
    // Poked over and over: she stamps her feet (DESIGN §6 鼠标互动).
    respond(pokes.current.length >= 4 ? "touch:poked" : "touch:poke");
    play("poke");
    interact("poke");
  };

  const toggleSound = () => {
    const next = !sound;
    setSoundOn(next);
    if (next) playSound("toggle", volume);
    else stopBeat.current();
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
  const openDashboard = () => {
    const to = openHref(data?.target ?? "#/");
    if (inShell) window.location.href = to.href;
    else window.open(to.href, to.target);
  };

  const onPointerDown = (e: React.PointerEvent) => {
    unlockSound();
    if (e.button !== 0 || e.ctrlKey) return; // Control-click is the menu on macOS
    const name = (e.target as Element).closest("[data-zone]")?.getAttribute("data-zone") as PetZone | null | undefined;
    const p: Press = { x: e.clientX, y: e.clientY, zone: name ?? null, mode: "press", timer: 0, pointer: e.pointerId };
    if (p.zone === "head")
      p.timer = window.setTimeout(() => {
        p.mode = "pat";
        setHolding("pat");
        setLastTouch(Date.now());
        play("pat");
        interact("pat");
      }, PAT_AFTER_MS);
    press.current = p;
  };
  const onPointerMove = (e: React.PointerEvent) => {
    const p = press.current;
    if (!p || (e.buttons & 1) === 0 || p.mode === "pat" || p.mode === "drag") return;
    const [dx, dy] = [e.clientX - p.x, e.clientY - p.y];
    if (p.mode === "press" && Math.hypot(dx, dy) > 5) {
      window.clearTimeout(p.timer);
      if (p.zone && PULL_FAR[p.zone]) {
        p.mode = "pull";
        try {
          (e.currentTarget as Element).setPointerCapture(p.pointer);
        } catch {
          // without capture the pull ends at the window's edge
        }
        play("pop");
      } else {
        p.mode = "drag";
        setParty(false);
        if (inShell) {
          setHolding("dangle");
          window.location.href = "linja://drag";
        }
      }
    }
    if (p.mode === "pull") {
      const box = figure.current?.getBoundingClientRect();
      if (!box) return;
      const k = 200 / box.width;
      const far = Math.hypot(dx, dy) * k;
      const most = (p.zone && PULL_FAR[p.zone]) || 40;
      const limit = far > 0 ? (most * (1 - Math.exp(-far / most))) / far : 0; // harder the further
      live.current.pull = { x: (p.x - box.left) * k, y: (p.y - box.top) * k, dx: dx * k * limit, dy: dy * k * limit };
    }
  };
  const onPointerUp = () => {
    const p = press.current;
    press.current = null;
    if (!p) return;
    window.clearTimeout(p.timer);
    if (p.mode === "pat") {
      const cross = growth.current?.emotion.id === "grumpy";
      window.setTimeout(() => {
        setHolding(null);
        if (cross) respond("touch:coax"); // made up
      }, 400);
      return;
    }
    if (p.mode === "pull") {
      live.current.pull = null;
      perform(p.zone ? CLICKED[p.zone].motion : "surprised");
      play("boing");
      return;
    }
    if (p.mode === "drag") {
      live.current.drag = { x: 0, y: 0 };
      setHolding(null);
      if (inShell) perform("land");
      return;
    }
    clicked(p.zone);
  };
  const clicked = (z: PetZone | null) => {
    if (party) {
      setParty(false);
      return;
    }
    const at = Date.now();
    const twice = at - clicks.current.at < DOUBLE_CLICK_MS;
    clicks.current.at = twice ? 0 : at;
    window.clearTimeout(clicks.current.timer);
    if (z === "head") {
      if (twice) toggleSound();
      else clicks.current.timer = window.setTimeout(poke, DOUBLE_CLICK_MS);
      return;
    }
    if (twice) {
      openDashboard();
      return;
    }
    if (z === "ear" && character === "tide") {
      perform("hattip");
      play("pop");
      return;
    }
    const answer = z ? CLICKED[z] : { motion: "wave" as MotionId, sound: "hello" as PetSound };
    perform(answer.motion);
    play(answer.sound);
    if (z === "hand") interact("highfive");
  };
  const onWheel = (e: React.WheelEvent) => {
    if ((e.target as Element).closest(".context-menu, .pet-bubble")) return; // those scroll
    const turned = wheel.current.turn(e.deltaY, e.timeStamp);
    if (!turned) return;
    perform(turned);
    play(turned === "spin" ? "pop" : turned === "dizzy" ? "giggle" : "land");
  };
  const onEnter = () => {
    setLastTouch(Date.now());
    if (Date.now() - lastWave.current > 60_000 && idle.current) {
      lastWave.current = Date.now();
      respond("touch:enter");
    }
  };
  const onContextMenu = (e: React.MouseEvent) => {
    e.preventDefault();
    unlockSound();
    setMenu({ x: e.clientX, y: e.clientY });
  };

  // ---------------------------------------------------------------- things to do together

  const throwHand = (mine: Throw) => {
    const hers = pick(THROWS);
    setGame({ stage: "shown", mine, hers });
    perform(hers, { ms: 1500 });
    play("clap");
    interact("rps");
    window.setTimeout(() => {
      const end = judge(mine, hers);
      respond(`play:${end}`);
      play(end === "win" ? "win" : end === "lose" ? "lose" : "giggle");
    }, 1500);
  };
  const stroll = () => {
    const toLeft = window.screenX + window.innerWidth / 2 > window.screen.width / 2;
    const side: 1 | -1 = toLeft ? -1 : 1;
    const go = (s: 1 | -1, dx: number) => {
      take.current += 1;
      window.clearTimeout(actTimer.current);
      setAct({ id: "walk", side: s, take: take.current });
      if (inShell) window.location.href = `linja://pet/walk?dx=${dx}&ms=3000`;
    };
    go(side, side * 300);
    window.setTimeout(() => perform("look"), 3050);
    window.setTimeout(() => go(side === 1 ? -1 : 1, 0), 5700); // 0: back to where she came from
    window.setTimeout(() => perform("wave"), 8750);
    setLastTouch(Date.now());
  };
  const answer = (choice: string) => {
    if (!line?.quiz || answered) return;
    api
      .petQuiz(line.quiz.question_id, choice)
      .then((a) => {
        setAnswered(a);
        respond(a.correct ? "on:right" : "feel:caring"); // a wrong answer is met with kindness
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
  const shows = ["working", "deadline", "submission"].includes(data.state) || (now - since.current) % SHOW_AGAIN_MS < SHOW_MS;
  const resting = (data.state === "idle" || !shows) && !line && !game && !party;
  const sleepy = resting && (hour >= 23 || hour < 7 || now - lastTouch > SLEEPY_AFTER_MS);
  let base = shows ? motionFor(data.state, working) : null;
  if (!base && sleepy && !zone) base = "sleep";
  if (!base && game?.stage === "choose") base = "rpsready";
  if (!base && line) base = line.quiz ? (answered ? "attention" : "think") : "attention";
  if (!base && zone) base = HOVERED[zone] ?? null;
  // At work she also looks up now and then.
  idle.current = (resting || data.state === "working") && !line && !game && !party && !sleepy && !zone && !holding && !act;
  busy.current = Boolean(holding || act || party || game || press.current);
  const now_: Act = holding ? { id: holding, side: 1, take: 0 } : (act ?? { id: base as MotionId, side: 1, take: 0 });
  seen(now_.id ?? null);
  const name = t(`petSettings.character.${data.character}`);

  return (
    <div className="pet" onPointerEnter={onEnter} onContextMenu={onContextMenu} onWheel={onWheel}>
      {talking ? (
        <PetTalk
          name={name}
          open={openHref}
          onClose={() => setTalking(false)}
          onWaiting={() => perform("think", { ms: 4000, touched: true })}
          onReply={(cue) => {
            if (cue) respond(cue);
            play("pop");
          }}
        />
      ) : said ? (
        <div className="pet-bubble pet-said" role="status">
          <p>
            <RichInline text={said} />
          </p>
        </div>
      ) : showState && data.bubble ? (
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
      ) : game ? (
        <div className="pet-bubble" role="status">
          <button className="pet-close" type="button" aria-label={t("pet.dismiss")} onClick={() => setGame(null)}>
            ×
          </button>
          <p>{game.stage === "choose" ? t("pet.rps.choose") : t(`pet.rps.${judge(game.mine, game.hers)}`, { mine: t(`pet.rps.${game.mine}`), hers: t(`pet.rps.${game.hers}`) })}</p>
          <div className="card-row">
            {game.stage === "choose" ? (
              THROWS.map((x) => (
                <button key={x} className="button" type="button" onClick={() => throwHand(x)}>
                  {t(`pet.rps.${x}`)}
                </button>
              ))
            ) : (
              <button className="button" type="button" onClick={() => setGame({ stage: "choose" })}>
                {t("pet.rps.again")}
              </button>
            )}
          </div>
        </div>
      ) : (
        line && <LineBubble line={line} answered={answered} onAnswer={answer} onQuiet={quiet} onClose={() => setLine(null)} />
      )}
      <div
        ref={figure}
        className={`pet-figure pet-${data.state}${data.urgent ? " pet-urgent" : ""}${evolving ? " pet-evolving" : ""}${look.phase ? ` pet-swap-${look.phase}` : ""}`}
        role="img"
        aria-label={t(`pet.state.${data.state}`)}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerCancel={onPointerUp}
      >
        <PetBody
          pet={look.shown.pet}
          form={look.shown.growth?.form ?? data.growth.form}
          motion={now_.id ?? null}
          side={now_.side}
          take={now_.take}
          blink={blink}
          live={live}
          badge={badge}
          wearing={look.shown.growth?.wearing ?? data.growth.wearing}
          onZone={(z) => {
            setZone(z);
            if (z) setLastTouch(Date.now());
          }}
        />
        {data.growth.follow !== null && (
          <span className="pet-follower">
            <Spirit id={data.growth.follow.id} look={data.growth.follow.look} />
          </span>
        )}
      </div>
      {menu && (
        <PetMenu
          at={menu}
          character={data.character}
          sound={sound}
          volume={volume}
          onClose={() => setMenu(null)}
          onOpen={openDashboard}
          onGrowth={() => {
            const to = openHref("#/companion");
            if (inShell) window.location.href = to.href;
            else window.open(to.href, to.target);
          }}
          growth={data.growth}
          onMotion={(id) => {
            setParty(false);
            perform(id);
            if (motionsAt("play:menu").includes(id)) interact("play");
            else if (motionOf(id).kind === "dance") interact("dance");
          }}
          onParty={() => {
            interact("dance");
            setParty(true);
          }}
          onGame={() => setGame({ stage: "choose" })}
          onStroll={stroll}
          onSound={toggleSound}
          onVolume={(v) => {
            playSound("toggle", v);
            saveAndReload({ "pet.volume": v });
          }}
          onQuiet={quiet}
          onHide={() => saveAndReload({ "pet.visible": false })}
          onSwitch={(pet) => saveAndReload({ "pet.character": pet })}
          onTalk={() => setTalking(true)}
        />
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

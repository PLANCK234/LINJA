import { useEffect, useRef, useState } from "react";
import { api, type Battle, type PetChatLine, type PetGrowth, type PetRosterEntry } from "../api";
import { PetBody } from "../components/PetBody";
import { RichInline } from "../components/Rich";
import { Spirit, spiritName } from "../components/Spirit";
import { SpiritBattle } from "../components/SpiritBattle";
import { Wear } from "../components/Wear";
import { localTime, t } from "../i18n";
import { useActor, useBlink } from "../petActor";
import { FORM_AT, type Form, type PetId } from "../petKinds";
import { canPlay, CUES, ONLY } from "../petLife";
import { motionsOf, type Kind, type MotionId } from "../petMotions";
import { useData } from "../useData";
import { Feedback } from "./Feedback";

/* The companion page (DESIGN §6 伙伴页): raising the pet, exploring, the collection, tasks. All
 * numbers and rules are the backend's (pet_growth.py, pet_spirits.py). */

type Tab = "home" | "talk" | "pets" | "explore" | "dex" | "diary";
const TABS: Tab[] = ["home", "talk", "pets", "explore", "dex", "diary"];
type Character = PetId;
const ATTRS = ["insight", "memory", "logic", "words", "craft", "grit"] as const;

export function feelingText(g: PetGrowth): string {
  return t(`pet.why.${g.emotion.why}`, g.emotion.params);
}

export function CompanionCard() {
  const { data } = useData(api.petGrowth, []);
  const settings = useData(api.settings, []);
  if (!data || !settings.data) return null;
  const left = data.quests.filter((q) => !q.done);
  return (
    <section className="section companion-card" aria-labelledby="companion-card">
      <a className="card companion-link" href="#/companion">
        <div className="companion-thumb">
          <PetBody pet={data.pet} form={data.form} motion={null} wearing={data.wearing} />
        </div>
        <div className="row-main">
          <h2 id="companion-card">
            {t(`petSettings.character.${data.pet}`)} · {t(`pet.form.${data.pet}.${data.form}`)} · {t("companion.level", { n: data.level })}
          </h2>
          <span>
            {t(`pet.feel.${data.emotion.id}`)} · {feelingText(data)}
          </span>
          <Bar value={data.xp} of={data.xp_need} label={t("companion.xp", { have: data.xp, need: data.xp_need })} />
          <span className="muted small">{left[0] ? questText(left[0].id, left[0].need) + ` · ${left[0].have} / ${left[0].need}` : t("companion.quest.paid")}</span>
        </div>
      </a>
    </section>
  );
}

export function CompanionPage() {
  const { data, error, authError, reload } = useData(api.petGrowth, []);
  const settings = useData(api.settings, []);
  const [tab, setTab] = useState<Tab>("home");
  const [note, setNote] = useState("");
  const character: Character = data?.pet ?? settings.data?.pet.character ?? "berry";
  useEffect(() => {
    api.petInteract("meet").then(reload, () => undefined);
  }, [reload]);
  if (!data || !settings.data) return <Feedback error={error} authError={authError} />;

  const attempt = async (what: () => Promise<unknown>): Promise<boolean> => {
    setNote("");
    try {
      await what();
      reload();
      return true;
    } catch (e) {
      setNote(t("companion.failed", { detail: e instanceof Error ? e.message : String(e) }));
      return false;
    }
  };
  return (
    <div className="companion">
      <h1>{t("companion.title")}</h1>
      <div className="segmented" role="tablist" aria-label={t("companion.tabs")}>
        {TABS.map((x) => (
          <button key={x} type="button" role="tab" aria-selected={tab === x} onClick={() => setTab(x)}>
            {t(`companion.tab.${x}`)}
          </button>
        ))}
      </div>
      <p role="status" className="companion-note">
        {note}
      </p>
      {tab === "home" && <Home growth={data} character={character} attempt={attempt} />}
      {tab === "talk" && <Talk growth={data} character={character} />}
      {tab === "pets" && <Pets growth={data} attempt={attempt} />}
      {tab === "explore" && <Explore growth={data} character={character} attempt={attempt} />}
      {tab === "dex" && <Dex growth={data} character={character} attempt={attempt} />}
      {tab === "diary" && <Diary growth={data} />}
    </div>
  );
}

type Attempt = (what: () => Promise<unknown>) => Promise<boolean>;

function Bar({ value, of, label, tone = "" }: { value: number; of: number; label: string; tone?: string }) {
  return (
    <div className={`bar ${tone}`} role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={of} aria-valuenow={Math.min(value, of)} title={label}>
      <span style={{ width: `${Math.max(0, Math.min(100, of ? (value / of) * 100 : 0))}%` }} />
    </div>
  );
}

// ------------------------------------------------------------------------------- partner

function Home({ growth, character, attempt }: { growth: PetGrowth; character: Character; attempt: Attempt }) {
  const { act, answer, perform } = useActor(growth, character);
  const blink = useBlink();
  const follower = growth.follow;
  const top = Math.max(60, ...ATTRS.map((a) => growth.attrs[a]));
  const after = (what: () => Promise<unknown>, cue: string) => {
    void attempt(what).then((ok) => {
      if (ok) answer(cue);
    });
  };
  return (
    <div className="companion-home">
      <section className="card companion-stage">
        <p className="companion-feel">
          <strong>{t(`pet.feel.${growth.emotion.id}`)}</strong> {feelingText(growth)}
        </p>
        <div className="companion-figure">
          <PetBody pet={character} form={growth.form} motion={act?.id ?? null} side={act?.side ?? 1} take={act?.take ?? 0} blink={blink} wearing={growth.wearing} />
          {follower && (
            <span className="companion-follower">
              <Spirit id={follower.id} look={follower.look} />
            </span>
          )}
        </div>
        <div className="card-row">
          <button className="button" type="button" onClick={() => after(() => api.petInteract("pat"), "touch:pat")}>
            {t("companion.play.pat")}
          </button>
          <button className="button" type="button" onClick={() => after(() => api.petInteract("highfive"), "touch:hand")}>
            {t("companion.play.highfive")}
          </button>
          <button
            className="button"
            type="button"
            onClick={() => {
              const known = motionsOf("dance").filter((id) => canPlay(id, { character, learned: growth.learned, learns: growth.learns }));
              void attempt(() => api.petInteract("dance"));
              perform(known[Math.floor(Math.random() * known.length)]!);
            }}
          >
            {t("companion.play.dance")}
          </button>
          <button className="button" type="button" onClick={() => after(() => api.petInteract("play"), "play:menu")}>
            {t("companion.play.play")}
          </button>
        </div>
      </section>

      <div className="companion-side">
        <section className="card">
          <div className="companion-level">
            <strong>{t("companion.level", { n: growth.level })}</strong>
            <span className="muted small">{t("companion.stars", { n: growth.stars })}</span>
          </div>
          <Bar value={growth.xp} of={growth.xp_need} label={t("companion.xp", { have: growth.xp, need: growth.xp_need })} />
          <p className="muted small">
            {t("companion.xp", { have: growth.xp, need: growth.xp_need })}
            {" · "}
            {t(`companion.stage.${growth.stage}`)} · {t("companion.bond", { n: growth.bond })} · {t("companion.days", { n: growth.days })}
            {growth.run > 1 ? ` · ${t("companion.run", { n: growth.run })}` : ""}
          </p>
          <h2>{t("companion.needs")}</h2>
          <dl className="companion-stats">
            {(["fullness", "energy", "joy"] as const).map((k) => (
              <div key={k}>
                <dt>{t(`companion.need.${k}`)}</dt>
                <dd>
                  <Bar value={growth.needs[k]} of={100} label={`${t(`companion.need.${k}`)} ${growth.needs[k]}`} tone={`bar-${k}`} />
                </dd>
              </div>
            ))}
          </dl>
        </section>
        <section className="card">
          <h2>{t("companion.attrs")}</h2>
          <p className="muted small">{t("companion.attrsHint")}</p>
          <dl className="companion-stats">
            {ATTRS.map((a) => (
              <div key={a} title={t(`companion.attrHint.${a}`)}>
                <dt>
                  {t(`companion.attr.${a}`)} <span className="muted small">{t(`companion.attrHint.${a}`)}</span>
                </dt>
                <dd>
                  <Bar value={growth.attrs[a]} of={top} label={`${t(`companion.attr.${a}`)} ${growth.attrs[a]}`} />
                  <span className="mono small">{growth.attrs[a]}</span>
                </dd>
              </div>
            ))}
          </dl>
        </section>
        <section className="card">
          <h2>{t("companion.snacks")}</h2>
          <ul className="companion-items">
            {growth.snacks.map((s) => (
              <li key={s.id}>
                <Snack id={s.id} />
                <span>{t(`companion.snack.${s.id}`)}</span>
                <span className="muted small">{t("companion.have", { n: s.n })}</span>
                <button className="button" type="button" disabled={!s.n} onClick={() => after(() => api.petFeed(s.id), "on:fed")}>
                  {t("companion.feed")}
                </button>
                <button className="button" type="button" disabled={growth.stars < s.cost} onClick={() => void attempt(() => api.petBuy(s.id))}>
                  {t("companion.buy", { n: s.cost })}
                </button>
              </li>
            ))}
          </ul>
        </section>
        <section className="card">
          <h2>{t("companion.wardrobe")}</h2>
          <ul className="companion-items">
            {growth.wear.map((w) => {
              const on = growth.wearing[w.slot] === w.id;
              const early = growth.level < w.level;
              return (
                <li key={w.id} className={early && !w.owned ? "is-early" : ""}>
                  <svg className="companion-wear" viewBox={WEAR_VIEW[w.id] ?? "-30 -30 60 60"} aria-hidden="true">
                    <Wear id={w.id} />
                  </svg>
                  <span>{t(`companion.wear.${w.id}`)}</span>
                  {w.owned ? (
                    <button className="button" type="button" aria-pressed={on} onClick={() => after(() => api.petWear(w.id), on ? "touch:near" : "on:dressed")}>
                      {t(on ? "companion.takeOff" : "companion.put")}
                    </button>
                  ) : early ? (
                    <span className="muted small">{t("companion.fromLevel", { n: w.level })}</span>
                  ) : (
                    <button className="button" type="button" disabled={growth.stars < w.cost} onClick={() => after(() => api.petBuy(w.id), "on:new_wear")}>
                      {t("companion.buy", { n: w.cost })}
                    </button>
                  )}
                </li>
              );
            })}
          </ul>
        </section>
      </div>
    </div>
  );
}

const WEAR_VIEW: Record<string, string> = {
  sprout: "-24 -28 48 36", starpin: "-12 -12 24 24", flower: "-15 -15 30 30", glasses: "-32 -16 64 32", shades: "-34 -14 68 28",
  scarf: "-28 -10 56 48", bell: "-24 -10 48 32", crown: "-24 -24 48 36", halo: "-30 -26 60 24", headphones: "-62 -44 124 72",
  wings: "-64 -40 128 60", aura: "-88 -30 176 60",
}; // prettier-ignore

function Snack({ id }: { id: string }) {
  const part = {
    milk: (
      <>
        <path className="sn-a" d="M14 14 L16 8 H32 L34 14 V40 Q34 43 31 43 H17 Q14 43 14 40 Z" />
        <path className="sn-b" d="M14 22 H34 V34 H14 Z" />
        <path className="sn-line" d="M28 8 L32 2" />
        <circle className="sn-c" cx="24" cy="28" r="4" />
      </>
    ),
    pudding: (
      <>
        <path className="sn-b" d="M8 38 Q24 46 40 38 L38 42 Q24 48 10 42 Z" />
        <path className="sn-gold" d="M12 38 L16 18 Q24 13 32 18 L36 38 Q24 43 12 38 Z" />
        <path className="sn-brown" d="M15 22 L16 18 Q24 13 32 18 L33 22 Q31 27 29 23 Q26 28 24 23 Q20 27 19 23 Q17 26 15 22 Z" />
        <circle className="sn-c" cx="24" cy="12" r="3.4" />
      </>
    ),
    bento: (
      <>
        <rect className="sn-dark" x="5" y="14" width="38" height="27" rx="5" />
        <rect className="sn-a" x="8" y="17" width="18" height="21" rx="3" />
        <rect className="sn-green" x="28" y="17" width="12" height="9" rx="2" />
        <circle className="sn-c" cx="34" cy="33" r="5" />
        <path className="sn-dark" d="M13 25 h8 v5 h-8 Z" />
      </>
    ),
    tea: (
      <>
        <path className="sn-a" d="M8 18 H34 L32 38 Q31 42 27 42 H15 Q11 42 10 38 Z" />
        <path className="sn-green" d="M10 22 H32 L31 28 H11 Z" />
        <path className="sn-line" d="M34 22 Q43 22 41 29 Q39 34 33 33 M16 12 Q14 8 17 5 M24 12 Q22 8 25 5" />
      </>
    ),
  }[id];
  return (
    <svg className="companion-snack" viewBox="0 0 48 48" aria-hidden="true">
      {part}
    </svg>
  );
}

// ------------------------------------------------------------------------------- explore

function Explore({ growth, character, attempt }: { growth: PetGrowth; character: Character; attempt: Attempt }) {
  const { data, reload } = useData(api.petSpirits, []);
  const [battle, setBattle] = useState<{ battle: Battle; course: number | null; unit: number | null } | null>(null);
  const [busy, setBusy] = useState(false);
  if (!data) return null;
  const go = (course: number | null, unit: number | null) => {
    setBusy(true);
    void attempt(async () => {
      const b = await api.petBattle(course, unit);
      setBattle({ battle: b, course, unit });
    }).finally(() => setBusy(false));
  };
  if (battle)
    return (
      <SpiritBattle
        key={battle.battle.id}
        start={battle.battle}
        growth={growth}
        character={character}
        onMore={() => go(battle.course, battle.unit)}
        onBack={() => {
          setBattle(null);
          reload();
        }}
      />
    );
  const known = new Map(data.spirits.map((s) => [s.id, s]));
  const around = (ids: number[]) => (
    <span className="explore-around">
      {ids.slice(0, 4).map((id) => {
        const s = known.get(id)!;
        return (
          <span key={id}>
            <Spirit id={id} look={s.look} state={s.state} />
          </span>
        );
      })}
    </span>
  );
  return (
    <>
      <p className="muted">{t("companion.explore.hint")}</p>
      <section className="section">
        <h2>{t("companion.meadow.title")}</h2>
        <div className="explore-grid">
          <button className="card explore-place" type="button" disabled={busy || !data.meadow.open} onClick={() => go(null, null)}>
            {around(data.meadow.around)}
            <span>{t(data.meadow.open ? "companion.meadow.hint" : "companion.meadow.closed")}</span>
          </button>
        </div>
      </section>
      {data.courses.map((c) => (
        <section className="section" key={c.id}>
          <h2>{c.code || c.name}</h2>
          <div className="explore-grid">
            {c.units.map((u) => (
              <button key={u.id} className="card explore-place" type="button" disabled={busy} onClick={() => go(c.id, u.id)}>
                {around(u.around)}
                <strong className="clip-2">{u.title || t("companion.explore.loose")}</strong>
                <span className="muted small">{t("companion.explore.points", { n: u.points })}</span>
              </button>
            ))}
          </div>
        </section>
      ))}
      {!data.courses.length && <p className="muted">{t("companion.explore.empty")}</p>}
    </>
  );
}

// ---------------------------------------------------------------------------- collection

const KINDS: Kind[] = ["dance", "act", "mood", "work", "touch"];

function Dex({ growth, character, attempt }: { growth: PetGrowth; character: Character; attempt: Attempt }) {
  const { data } = useData(api.petSpirits, []);
  const [what, setWhat] = useState<"spirits" | "motions">("spirits");
  return (
    <>
      <div className="segmented" role="tablist" aria-label={t("companion.tab.dex")}>
        {(["spirits", "motions"] as const).map((x) => (
          <button key={x} type="button" role="tab" aria-selected={what === x} onClick={() => setWhat(x)}>
            {t(`companion.dex.${x}`)}
          </button>
        ))}
      </div>
      {what === "motions" ? (
        <Motions growth={growth} character={character} />
      ) : (
        data && (
          <section className="section">
            <h2>
              {t("companion.dex.spirits")}{" "}
              <span className="muted small">
                {t("companion.dex.count", { have: data.spirits.filter((s) => s.state === "friend" || s.state === "mastered").length, all: data.spirits.length })}
              </span>
            </h2>
            <ul className="dex-grid">
              {data.spirits.map((s) => (
                <li key={s.id} className={`card dex-item is-${s.state}`}>
                  <span className="dex-no mono small">{String(s.id).padStart(2, "0")}</span>
                  <Spirit id={s.id} look={s.look} state={s.state} />
                  <span className="small">{s.state === "unknown" ? t("companion.dex.unknown") : spiritName(s.id)}</span>
                  <span className="muted small">{s.state === "unknown" ? t(`companion.dex.rarity.${s.rarity}`) : t(`companion.dex.state.${s.state}`)}</span>
                  {(s.state === "friend" || s.state === "mastered") && (
                    <button className="button" type="button" aria-pressed={growth.follow?.id === s.id} onClick={() => void attempt(() => api.petFollow(growth.follow?.id === s.id ? null : s.id))}>
                      {t(growth.follow?.id === s.id ? "companion.dex.unfollow" : "companion.dex.follow")}
                    </button>
                  )}
                </li>
              ))}
            </ul>
          </section>
        )
      )}
    </>
  );
}

function Motions({ growth, character }: { growth: PetGrowth; character: Character }) {
  const [shown, setShown] = useState<MotionId | null>(null);
  const [take, setTake] = useState(0);
  const blink = useBlink();
  const name = t(`petSettings.character.${character}`);
  return (
    <>
      <p className="muted section">{t("companion.dex.motionHint")}</p>
      <div className="dex-motions">
        <div className="card dex-player">
          {shown && ONLY[shown] && ONLY[shown] !== character ? (
            <PetBody pet={ONLY[shown]} form={1} motion={shown} take={take} blink={blink} />
          ) : (
            <PetBody pet={character} form={growth.form} motion={shown} take={take} blink={blink} wearing={growth.wearing} />
          )}
          <p className="small">{shown ? `${t(`pet.motion.${shown}`)} · ${when(shown)}` : t("companion.dex.watch", { name })}</p>
        </div>
        <div>
          {KINDS.map((kind) => {
            const all = motionsOf(kind);
            const have = all.filter((id) => growth.motions.includes(id));
            return (
              <section key={kind}>
                <h2>
                  {t(`companion.dex.kind.${kind}`)} <span className="muted small">{t("companion.dex.count", { have: have.length, all: all.length })}</span>
                </h2>
                <ul className="dex-list">
                  {all.map((id) => {
                    const seen = growth.motions.includes(id);
                    const level = growth.learns[id];
                    const only = ONLY[id];
                    return (
                      <li key={id}>
                        <button
                          type="button"
                          className={`dex-chip${seen ? "" : " is-unknown"}`}
                          disabled={!seen}
                          aria-pressed={shown === id}
                          onClick={() => {
                            setShown(id);
                            setTake((n) => n + 1);
                          }}
                        >
                          <strong>{seen || (level && growth.level >= level) ? t(`pet.motion.${id}`) : "· · ·"}</strong>
                          <span className="small">
                            {level && growth.level < level ? t("companion.dex.learn", { n: level }) : only && only !== character ? t("companion.dex.only", { name: t(`petSettings.character.${only}`) }) : when(id)}
                          </span>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              </section>
            );
          })}
        </div>
      </div>
    </>
  );
}

function when(id: MotionId): string {
  return t("companion.dex.when", { when: t(`pet.cue.${CUES[id][0]!.replace(":", ".")}`) });
}

// ------------------------------------------------------------------------ talking

/** A conversation with the pet: Main answers in its voice from what LINJA knows (REQUIREMENTS 五只桌宠). */
function Talk({ growth, character }: { growth: PetGrowth; character: Character }) {
  const { data, reload } = useData(api.petChat, []);
  const { act, answer } = useActor(growth, character);
  const blink = useBlink();
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const name = t(`petSettings.character.${character}`);
  const waiting = (data ?? []).some((l) => l.status === "pending");
  const newest = useRef<number | null>(null);
  // While an answer is on its way, look again now and then; when it comes, the pet acts it out.
  useEffect(() => {
    if (!waiting) return undefined;
    const timer = window.setInterval(reload, 1500);
    return () => window.clearInterval(timer);
  }, [waiting, reload]);
  useEffect(() => {
    if (!data) return;
    const done = data.filter((l) => l.speaker === "pet" && l.status === "done");
    const last = done[done.length - 1];
    if (newest.current !== null && last && last.id > newest.current && last.motion) answer(last.motion);
    newest.current = last?.id ?? 0;
  }, [data, answer]);
  const send = (said: string) => {
    if (!said.trim() || waiting) return;
    setError("");
    setText("");
    api
      .petChatPost(said.trim())
      .then(reload)
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)));
  };
  return (
    <div className="companion-talk">
      <section className="card companion-stage">
        <div className="companion-figure">
          <PetBody pet={character} form={growth.form} motion={act?.id ?? (waiting ? "think" : null)} side={act?.side ?? 1} take={act?.take ?? 0} blink={blink} wearing={growth.wearing} />
        </div>
        <p className="muted small">{t("companion.talk.hint", { name })}</p>
      </section>
      <section className="card stack">
        <ol className="chat-lines" aria-live="polite">
          {(data ?? []).map((l) => (
            <ChatLine key={l.id} line={l} name={name} />
          ))}
          {data && !data.length && <li className="muted">{t("companion.talk.empty", { name })}</li>}
        </ol>
        {error && (
          <p className="pet-wrong" role="alert">
            {error}
          </p>
        )}
        <form
          className="chat-form"
          onSubmit={(e) => {
            e.preventDefault();
            send(text);
          }}
        >
          <input className="input" value={text} maxLength={500} placeholder={t("pet.chat.placeholder", { name })} aria-label={t("pet.chat.placeholder", { name })} onChange={(e) => setText(e.target.value)} disabled={waiting} />
          <button className="button button-primary" type="submit" disabled={waiting || !text.trim()}>
            {t("pet.chat.send")}
          </button>
          <button className="button" type="button" disabled={waiting} onClick={() => send(t("pet.chat.reportAsk"))}>
            {t("pet.chat.report")}
          </button>
        </form>
        <p className="muted small">{t("companion.talk.cost")}</p>
      </section>
    </div>
  );
}

function ChatLine({ line, name }: { line: PetChatLine; name: string }) {
  const mine = line.speaker === "user";
  return (
    <li className={`chat-line ${mine ? "is-mine" : "is-pet"}`}>
      <span className="muted small">{mine ? t("companion.talk.me") : name}</span>
      {line.status === "pending" ? (
        <p className="muted">{t("pet.chat.thinking", { name })}</p>
      ) : line.status === "failed" ? (
        <p className="pet-wrong">{t("pet.chat.failed", { why: line.body ?? "" })}</p>
      ) : (
        <p>
          <RichInline text={line.body ?? ""} />
          {line.href && (
            <>
              {" "}
              <a href={line.href}>{t("pet.chat.open")}</a>
            </>
          )}
        </p>
      )}
    </li>
  );
}

// ------------------------------------------------------------------------ the five

/** All five, each with its own level and form; one is out at a time. Stories open with the forms. */
function Pets({ growth, attempt }: { growth: PetGrowth; attempt: Attempt }) {
  const { data, reload } = useData(api.petRoster, [growth.pet]);
  const [open, setOpen] = useState<PetId>(growth.pet);
  if (!data?.length) return null;
  const chosen = data.find((r) => r.pet === open) ?? data[0]!;
  return (
    <div className="companion-pets">
      <ul className="pet-roster" aria-label={t("companion.pets.title")}>
        {data.map((r) => (
          <li key={r.pet}>
            <button type="button" className="card pet-roster-item" aria-pressed={open === r.pet} onClick={() => setOpen(r.pet)}>
              <span className="pet-roster-figure" aria-hidden="true">
                <PetBody pet={r.pet} form={r.form} motion={null} />
              </span>
              <strong>{t(`petSettings.character.${r.pet}`)}</strong>
              <span className="small">
                {t(`pet.form.${r.pet}.${r.form}`)} · {t("companion.level", { n: r.level })}
              </span>
              {r.active && <span className="muted small">{t("companion.pets.out")}</span>}
            </button>
          </li>
        ))}
      </ul>
      <PetStory entry={chosen} onOut={() => void attempt(() => api.updateSettings({ "pet.character": chosen.pet })).then(reload)} />
    </div>
  );
}

function PetStory({ entry, onOut }: { entry: PetRosterEntry; onOut: () => void }) {
  const name = t(`petSettings.character.${entry.pet}`);
  return (
    <section className="card stack">
      <div className="card-row">
        <h2>
          {name} · {t(`pet.form.${entry.pet}.${entry.form}`)}
        </h2>
        {entry.active ? (
          <span className="muted small">{t("companion.pets.isOut", { name })}</span>
        ) : !entry.unlocked ? (
          <span className="muted small">{t("companion.pets.lockedHint")}</span>
        ) : (
          <button className="button button-primary" type="button" onClick={onOut}>
            {t("companion.pets.takeOut", { name })}
          </button>
        )}
      </div>
      <p className="muted">{t(`petSettings.character.${entry.pet}Hint`)}</p>
      <Bar value={entry.xp} of={entry.xp_need} label={t("companion.xp", { have: entry.xp, need: entry.xp_need })} />
      <ol className="pet-forms">
        {([1, 2, 3, 4] as Form[]).map((f) => {
          const reached = entry.form >= f;
          return (
            <li key={f} className={reached ? "" : "is-locked"}>
              <span className="pet-forms-figure" aria-hidden="true">
                {reached ? <PetBody pet={entry.pet} form={f} motion={null} /> : <span className="pet-forms-lock">?</span>}
              </span>
              <strong>{reached ? t(`pet.form.${entry.pet}.${f}`) : t("companion.pets.locked")}</strong>
              <span className="muted small">{t("companion.level", { n: FORM_AT[f] })}</span>
            </li>
          );
        })}
      </ol>
      <h3>{t("companion.pets.story")}</h3>
      <ol className="pet-story">
        {([1, 2, 3, 4] as Form[]).map((f) => (
          <li key={f} className={entry.form >= f ? "" : "is-locked"}>
            {entry.form >= f ? t(`story.${entry.pet}.${f}`) : t("companion.pets.storyLocked", { n: FORM_AT[f] })}
          </li>
        ))}
      </ol>
    </section>
  );
}

// -------------------------------------------------------------------- tasks and memories

function questText(id: string, n: number): string {
  return t(`companion.quest.${id}`, { n });
}

function Diary({ growth }: { growth: PetGrowth }) {
  return (
    <>
      <section className="section">
        <h2>{t("companion.quests")}</h2>
        <ul className="group">
          {growth.quests.map((q) => (
            <li className="row" key={q.id}>
              <div className="row-main">
                <span>{questText(q.id, q.need)}</span>
                <Bar value={q.have} of={q.need} label={`${q.have} / ${q.need}`} />
              </div>
              <span className="row-end muted small">{q.paid ? t("companion.quest.paid") : `${q.have} / ${q.need} · ${t(["care", "show", "meadow"].includes(q.id) ? "companion.quest.rewardCare" : "companion.quest.reward")}`}</span>
            </li>
          ))}
        </ul>
        <p className="muted small">{t("companion.rules")}</p>
      </section>
      <section className="section">
        <h2>{t("companion.memories")}</h2>
        {growth.memories.length ? (
          <ul className="group">
            {growth.memories.map((m, i) => (
              <li className="row" key={`${m.kind}:${m.item}:${i}`}>
                <span className="row-main">{t(`companion.memory.${m.kind}`, { item: m.item, title: m.kind === "friend" || m.kind === "master" ? spiritName(Number(m.item)) : "" })}</span>
                <time className="row-meta" dateTime={m.at}>
                  {localTime(m.at)}
                </time>
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted">{t("companion.memories.empty")}</p>
        )}
      </section>
    </>
  );
}


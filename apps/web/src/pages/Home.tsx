import { useEffect, useRef, useState } from "react";
import { api, type PetChatLine, type PetGrowth, type PetUnlocks } from "../api";
import { PetBody } from "../components/PetBody";
import { PetSwitch } from "../components/PetSwitch";
import { RichInline } from "../components/Rich";
import { t } from "../i18n";
import { useActor, useBlink } from "../petActor";
import { PETS, type PetId } from "../petKinds";
import { useData } from "../useData";
import { useSwap } from "../petSwap";
import { TodayPage } from "./Today";

/* The home page (REQUIREMENTS §8.1, DESIGN 首页): Main, who looks like the student's pet. Say what
 * you want to learn, ask for a report or what LINJA can do; what can be done at once the backend
 * does (/api/home/say) and the pet says so. Below it, what stands today. */

export function HomePage() {
  const unlocks = useData(api.petUnlocks, []);
  const growth = useData(api.petGrowth, []);
  if (!unlocks.data || !growth.data) return <TodayPage />;
  const reload = () => {
    unlocks.reload();
    growth.reload();
  };
  if (unlocks.data.first) return <ChoosePet unlocks={unlocks.data} first onChosen={reload} />;
  return (
    <div>
      <MainDesk growth={growth.data} />
      <TodayPage />
    </div>
  );
}

const STARTERS = ["home.start.learn", "home.start.report", "home.start.what"] as const;

function MainDesk({ growth }: { growth: PetGrowth }) {
  const pet = growth.pet;
  const { data, reload } = useData(api.petChat, [pet]);
  const { act, answer } = useActor(growth, pet);
  const blink = useBlink();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const log = useRef<HTMLOListElement>(null);
  const newest = useRef<number | null>(null);
  const waiting = busy || (data ?? []).some((l) => l.status === "pending");
  const name = t(`petSettings.character.${pet}`);
  const look = useSwap({ pet, form: growth.form, wearing: growth.wearing }, pet);

  useEffect(() => {
    if (!waiting) return undefined;
    const timer = window.setInterval(reload, 1500);
    return () => window.clearInterval(timer);
  }, [waiting, reload]);
  // A new answer: the pet acts it out, and the conversation scrolls to it.
  useEffect(() => {
    if (!data) return;
    const done = data.filter((l) => l.speaker === "pet" && l.status === "done");
    const last = done[done.length - 1];
    if (newest.current !== null && last && last.id > newest.current && last.motion) answer(last.motion);
    newest.current = last?.id ?? 0;
    log.current?.scrollTo({ top: log.current.scrollHeight });
  }, [data, answer]);

  const send = (said: string) => {
    if (!said.trim() || waiting) return;
    setText("");
    setError(null);
    setBusy(true);
    api
      .homeSay(said.trim())
      .then(reload, (e: unknown) => setError(e instanceof Error ? e.message : String(e)))
      .finally(() => setBusy(false));
  };
  const lines = data ?? [];
  const lastPet = [...lines].reverse().find((l) => l.speaker === "pet");

  return (
    <section className="main-desk" aria-labelledby="main-desk">
      <div className="main-desk-pet">
        {lastPet && (
          <div className="pet-bubble main-desk-bubble" role="status">
            <p>{lastPet.status === "pending" ? t("pet.chat.thinking", { name }) : <RichInline text={lastPet.body ?? ""} />}</p>
          </div>
        )}
        <div className={`main-desk-figure${look.phase ? ` pet-swap-${look.phase}` : ""}`}>
          <PetBody pet={look.shown.pet} form={look.shown.form} motion={act?.id ?? (waiting ? "think" : null)} side={act?.side ?? 1} take={act?.take ?? 0} blink={blink} wearing={look.shown.wearing} />
        </div>
        <h1 id="main-desk" className="main-desk-name">
          {t("home.iam", { name })}
        </h1>
        <span className="muted small">
          {t(`pet.form.${pet}.${growth.form}`)} · {t("companion.level", { n: growth.level })}
        </span>
        <PetSwitch name={name} />
      </div>
      <div className="card stack main-desk-talk">
        <ol className="chat-lines" ref={log} aria-live="polite">
          {lines.length === 0 && <li className="muted">{t("home.hello", { name })}</li>}
          {lines.map((l) => (
            <Line key={l.id} line={l} name={name} />
          ))}
        </ol>
        {error && (
          <p className="pet-wrong small" role="alert">
            {error}
          </p>
        )}
        <div className="card-row home-starters">
          {STARTERS.map((k) => (
            <button key={k} className="button" type="button" disabled={waiting} onClick={() => (k === "home.start.learn" ? setText(t("home.start.learnText")) : send(t(`${k}Text`)))}>
              {t(k)}
            </button>
          ))}
        </div>
        <form
          className="chat-form"
          onSubmit={(e) => {
            e.preventDefault();
            send(text);
          }}
        >
          <input className="input" value={text} maxLength={2000} placeholder={t("home.placeholder", { name })} aria-label={t("home.placeholder", { name })} onChange={(e) => setText(e.target.value)} disabled={waiting} />
          <button className="button button-primary" type="submit" disabled={waiting || !text.trim()}>
            {t("pet.chat.send")}
          </button>
        </form>
        <span className="muted small">{t("home.cost")}</span>
      </div>
    </section>
  );
}

function Line({ line, name }: { line: PetChatLine; name: string }) {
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

/** The first pet, or a new one when a place is free (REQUIREMENTS 五只桌宠). */
function ChoosePet({ first, onChosen }: { unlocks: PetUnlocks; first: boolean; onChosen: () => void }) {
  const [error, setError] = useState<string | null>(null);
  const choose = (pet: PetId) =>
    void api.petChoose(pet).then(onChosen, (e: unknown) => setError(e instanceof Error ? e.message : String(e)));
  // All five can be chosen (2026-11-27): the list is every pet, not the ones "not unlocked yet",
  // which became none and left the first choice empty (the home page stuck on it).
  const open = PETS;
  return (
    <section className="section stack" aria-labelledby="choose-pet">
      <h1 id="choose-pet">{first ? t("home.choose.first") : t("home.choose.more")}</h1>
      <p className="muted">{first ? t("home.choose.firstHint") : t("home.choose.moreHint")}</p>
      <ul className="choose-pet">
        {open.map((p) => (
          <li key={p}>
            <button type="button" className="card choose-pet-item" onClick={() => choose(p)}>
              <span className="choose-pet-figure" aria-hidden="true">
                <PetBody pet={p} form={1} motion={null} />
              </span>
              <strong>{t(`petSettings.character.${p}`)}</strong>
              <span className="muted small">{t(`petSettings.character.${p}Hint`)}</span>
              <span className="button button-primary">{t("home.choose.this")}</span>
            </button>
          </li>
        ))}
      </ul>
      {error && <p className="pet-wrong small">{error}</p>}
    </section>
  );
}

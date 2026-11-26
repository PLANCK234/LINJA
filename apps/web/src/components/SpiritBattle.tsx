import { useEffect, useRef, useState } from "react";
import { api, type Battle, type PetGrowth, type Throw } from "../api";
import { t } from "../i18n";
import { useActor, useBlink } from "../petActor";
import { FillStem } from "../pages/Practice";
import { questionShown } from "../question";
import type { PetId } from "../petKinds";
import { PetBody } from "./PetBody";
import { asMath, Rich, RichInline } from "./Rich";
import { Spirit, spiritName } from "./Spirit";

/* A challenge (DESIGN §6 挑战画面): her on the left, the spirit on the right, one question at a time.
 * The backend keeps score; this shows it. Keys: 1-4, t / f, Enter. */

export function SpiritBattle({ start, growth, character, onMore, onBack }: { start: Battle; growth: PetGrowth; character: PetId; onMore: () => void; onBack: () => void }) {
  const [battle, setBattle] = useState(start);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [mood, setMood] = useState<"" | "hit" | "attack" | "happy" | "faint">("");
  const [shownLast, setShownLast] = useState(false); // the last answer is still on the page
  const began = useRef(Date.now());
  const { act, answer: react } = useActor(growth, character, false);
  const blink = useBlink();
  const name = t(`petSettings.character.${character}`);
  const title = spiritName(battle.spirit.id);
  const met = useRef(start.spirit.state).current; // as they met
  const meadow = battle.game === "meadow";
  const q = shownLast ? (battle.last?.question ?? null) : battle.question;
  const over = battle.status !== "open";

  useEffect(() => {
    react("on:encounter");
  }, [react]);

  const submit = (given: string) => {
    if (busy || (shownLast && !meadow) || over || (!meadow && !battle.question)) return;
    setBusy(true);
    setNote(null);
    api
      .petBattleAnswer(battle.id, given, Math.round((Date.now() - began.current) / 1000))
      .then((b) => {
        setBattle(b);
        setShownLast(true);
        if (b.last?.correct !== null) react(b.last?.correct ? "on:battle_hit" : "on:battle_hurt");
        setMood(b.last?.correct ? "hit" : b.last?.correct === null ? "" : "attack");
        if (b.status !== "open")
          window.setTimeout(() => {
            react(b.status === "won" ? (b.won?.mastered ? "on:spirit_master" : b.won?.friend ? "on:spirit_friend" : "on:battle_won") : "on:battle_lost");
            setMood(b.status === "won" ? "happy" : "");
          }, 1500);
      })
      .catch((e: unknown) => setNote(t("companion.failed", { detail: e instanceof Error ? e.message : String(e) })))
      .finally(() => setBusy(false));
  };
  const next = () => {
    setShownLast(false);
    setMood("");
    setDraft("");
    began.current = Date.now();
  };
  const leave = () => {
    void api.petBattleLeave(battle.id).catch(() => undefined);
    onBack();
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey || (e.target as Element | null)?.closest("input, textarea")) return;
      if (shownLast && e.key === "Enter" && !(e.target as Element | null)?.closest("button")) next();
      if (shownLast || over || !battle.question) return;
      if (battle.question.kind === "true_false") {
        if (e.key === "t" || e.key === "T") submit("true");
        if (e.key === "f" || e.key === "F") submit("false");
      } else if (battle.question.kind === "choice") {
        const option = battle.question.options[Number(e.key) - 1];
        if (option !== undefined) submit(option);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const last = shownLast ? battle.last : undefined;
  const shown = q ? questionShown(q) : null;
  const label = (o: string) => (q?.kind === "true_false" ? t(`practice.tf.${o}`) : (shown?.shownOptions[q?.options.indexOf(o) ?? -1] ?? o));
  const given = last?.given;
  return (
    <section className="battle" aria-label={t("companion.battle.region")}>
      <div className={`battle-field${mood ? ` is-${mood}` : ""}`}>
        <div className="battle-side">
          <Hearts n={battle.hearts} full={battle.hearts_full} label={t("companion.battle.hearts", { name, n: battle.hearts, full: battle.hearts_full })} />
          <div className="battle-pet">
            <PetBody pet={character} form={growth.form} motion={act?.id ?? null} side={act?.side ?? 1} take={act?.take ?? 0} blink={blink} wearing={growth.wearing} />
          </div>
          <span className="small">{name}</span>
        </div>
        <div className="battle-side">
          <div className="battle-bar" role="img" aria-label={t("companion.battle.foe", { n: battle.foe, full: battle.foe_full })}>
            {Array.from({ length: battle.foe_full }, (_, i) => (
              <span key={i} className={i < battle.foe ? "is-full" : ""} />
            ))}
          </div>
          <div className="battle-spirit">
            <Spirit id={battle.spirit.id} look={battle.spirit.look} state={battle.spirit.state === "mastered" ? "mastered" : "friend"} mood={mood} />
          </div>
          <span className="small">{title}</span>
        </div>
      </div>

      <p className="battle-say" role="status">
        {over && !shownLast
          ? ending(battle, title)
          : last && meadow
            ? t(`companion.meadow.${last.correct === null ? "draw" : last.correct ? "win" : "lose"}`, { mine: t(`pet.rps.${HAND[last.given as Throw]}`), theirs: t(`pet.rps.${HAND[last.theirs ?? "rock"]}`), title })
            : last
            ? last.correct
              ? t(last.hit > 1 ? "companion.battle.hit2" : "companion.battle.hit")
              : <RichInline text={t("companion.battle.hurt", { answer: q?.kind === "fill" ? asMath(shown?.shownAnswer ?? "") : label(q?.answer ?? "") })} />
            : battle.combo >= 2
              ? t("companion.battle.combo", { n: battle.combo })
              : t(met === "friend" || met === "mastered" ? "companion.battle.again" : "companion.battle.met", { title })}
      </p>

      {meadow && !over && (
        <div className="battle-throws" role="group" aria-label={t("pet.rps.choose")}>
          {(["rock", "scissors", "paper"] as const).map((x) => (
            <button key={x} className="button button-large" type="button" disabled={busy} onClick={() => submit(x)}>
              {t(`pet.rps.${HAND[x]}`)}
            </button>
          ))}
        </div>
      )}
      {q && shown && (!over || shownLast) && (
        <div className="battle-question">
          {q.kind === "fill" && !last ? (
            <FillStem key={q.id} q={q} value={draft} onChange={setDraft} onEnter={() => draft.trim() && submit(draft)} />
          ) : (
            <Rich className="question-stem" text={shown.stem} />
          )}
          {q.kind !== "fill" && (
            <div className={q.kind === "true_false" ? "quiz-window-tf" : "quiz-window-options"} role="group">
              {(q.kind === "true_false" ? ["true", "false"] : q.options).map((o, i) => {
                const state = !last ? "" : o === q.answer ? " is-right" : o === given ? " is-wrong" : " is-dim";
                return (
                  <button key={o} className={`quiz-option${state}`} type="button" disabled={Boolean(last) || busy} onClick={() => submit(o)}>
                    <span className="quiz-key mono">{q.kind === "true_false" ? (o === "true" ? "t" : "f") : i + 1}</span>
                    <Rich className="inline" text={label(o)} />
                  </button>
                );
              })}
            </div>
          )}
          {last && shown.explanation && (
            <details className="battle-why" open={!last.correct}>
              <summary>{t("companion.battle.why")}</summary>
              <Rich text={shown.explanation} />
            </details>
          )}
        </div>
      )}
      {note && <p role="status">{note}</p>}
      <div className="card-row">
        {over ? (
          shownLast ? (
            <button className="button button-primary" type="button" autoFocus onClick={next}>
              {t("companion.battle.next")}
            </button>
          ) : (
            <>
              {!meadow && (
                <button className="button button-primary" type="button" autoFocus onClick={onMore}>
                  {t("companion.battle.more")}
                </button>
              )}
              <button className="button" type="button" onClick={onBack}>
                {t("companion.battle.back")}
              </button>
            </>
          )
        ) : last && !meadow ? (
          <button className="button button-primary" type="button" autoFocus onClick={next}>
            {t("companion.battle.next")}
          </button>
        ) : (
          <>
            {q?.kind === "fill" && (
              <>
                <button className="button button-primary" type="button" disabled={busy || !draft.trim()} onClick={() => submit(draft)}>
                  {t("companion.battle.check")}
                </button>
                <button className="button" type="button" disabled={busy} onClick={() => submit("")}>
                  {t("companion.battle.dontKnow")}
                </button>
              </>
            )}
            <button className="button" type="button" onClick={leave}>
              {t("companion.battle.leave")}
            </button>
          </>
        )}
      </div>
    </section>
  );
}

/** The hands' names are the pet's own (petGestures.ts). */
const HAND: Record<Throw, string> = { rock: "rock", scissors: "scissors", paper: "paperhand" };

function ending(b: Battle, title: string): string {
  if (b.status === "lost") return t(b.game === "meadow" ? "companion.meadow.lost" : "companion.battle.lost");
  if (b.status === "left") return t("companion.battle.left");
  if (b.won?.mastered) return t("companion.battle.won.mastered", { title });
  if (b.won?.friend) return t("companion.battle.won.friend", { title });
  if (b.won?.counted && b.spirit.state !== "mastered") return t("companion.battle.won.counted", { n: b.spirit.wins });
  return t("companion.battle.won.plain");
}

function Hearts({ n, full, label }: { n: number; full: number; label: string }) {
  return (
    <div className="battle-hearts" role="img" aria-label={label}>
      {Array.from({ length: full }, (_, i) => (
        <svg key={i} viewBox="0 0 24 24" className={i < n ? "is-full" : ""}>
          <path d="M12 20 C2 13 3 5 8 5 C10.5 5 12 7 12 8 C12 7 13.5 5 16 5 C21 5 22 13 12 20 Z" />
        </svg>
      ))}
    </div>
  );
}

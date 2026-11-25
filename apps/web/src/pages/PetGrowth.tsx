import { useEffect, useState } from "react";
import { api, type PetGrowth } from "../api";
import { localTime, t } from "../i18n";
import { useData } from "../useData";
import { Feedback } from "./Feedback";

function Status({ growth }: { growth: PetGrowth }) {
  const [now, setNow] = useState(Date.now);
  const expires = growth.mood_until ? Date.parse(growth.mood_until) : 0;
  useEffect(() => {
    setNow(Date.now());
    if (expires <= Date.now()) return undefined;
    const timer = window.setTimeout(() => setNow(Date.now()), expires - Date.now() + 10);
    return () => window.clearTimeout(timer);
  }, [expires]);

  return (
    <>
      <p>{t(`pet.growth.stage.${growth.stage}`)} · {t(`pet.growth.mood.${expires > now ? growth.mood : "calm"}`)}</p>
      <p className="muted">{t("pet.growth.stats", { affinity: growth.affinity, days: growth.learning_days, stars: growth.stars })}</p>
    </>
  );
}

export function PetGrowthCard() {
  const { data } = useData(api.petGrowth, []);
  if (!data) return null;
  return (
    <section className="section" aria-labelledby="pet-growth">
      <h2 id="pet-growth">{t("pet.growth.title")}</h2>
      <Status growth={data} />
      <a className="button" href="#/companion">{t("pet.growth.collection")}</a>
    </section>
  );
}

export function PetGrowthPage() {
  const { data, error, authError, reload } = useData(api.petGrowth, []);
  const [pending, setPending] = useState<string | null>(null);
  const [message, setMessage] = useState("");
  if (!data) return <Feedback error={error} authError={authError} />;

  const unlock = async (id: string) => {
    setPending(id);
    setMessage("");
    try {
      const next = await api.petUnlock(id);
      const unlocked = next.skills.some((skill) => skill.id === id && skill.unlocked);
      setMessage(t(unlocked ? "pet.growth.unlockedMessage" : "pet.growth.notReady", { title: t(`pet.motion.${id}`) }));
      reload();
    } catch {
      setMessage(t("pet.growth.unlockError"));
    } finally {
      setPending(null);
    }
  };

  return (
    <div>
      <h1>{t("pet.growth.title")}</h1>
      <Status growth={data} />
      <section className="section">
        <h2>{t("pet.growth.today")}</h2>
        <p>{t("pet.growth.effort", { n: data.today_effort })}</p>
        <p className="muted">{t(data.today_reviewed ? "pet.growth.reviewDone" : "pet.growth.reviewGoal")}</p>
      </section>
      <section className="section">
        <h2>{t("pet.growth.collection")}</h2>
        <p role="status">{message}</p>
        <div className="group">
          {data.skills.map((skill) => (
            <div className="row" key={skill.id}>
              <div className="row-main">
                <strong>{t(`pet.motion.${skill.id}`)}</strong>
                <span className="row-meta">{skill.unlocked ? t("pet.growth.available") : t("pet.growth.requirements", { affinity: skill.affinity, days: skill.days, stars: skill.stars })}</span>
              </div>
              {!skill.unlocked && (
                <button className="button" type="button" onClick={() => void unlock(skill.id)} disabled={!skill.ready || pending !== null}>
                  {t(pending === skill.id ? "pet.growth.unlocking" : "pet.growth.unlock")}
                </button>
              )}
            </div>
          ))}
        </div>
      </section>
      <section className="section">
        <h2>{t("pet.growth.memories")}</h2>
        {data.memories.length ? (
          <ul className="group">
            {data.memories.map(({ kind, at, skill }) => (
              <li className="row" key={`${kind}:${skill ?? ""}:${at}`}>
                <span className="row-main">{t(`pet.growth.memory.${kind}`, { title: skill ? t(`pet.motion.${skill}`) : "" })}</span>
                <time className="row-meta" dateTime={at}>{localTime(at)}</time>
              </li>
            ))}
          </ul>
        ) : <p className="muted">{t("pet.growth.empty")}</p>}
      </section>
    </div>
  );
}

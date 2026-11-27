import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { t } from "../i18n";
import type { PetGrowth } from "../api";
import { canPlay } from "../petLife";
import { PETS, type PetId } from "../petKinds";
import { motionsOf, type Kind, type MotionId } from "../petMotions";

/* The pet's right-click menu (DESIGN §6 鼠标互动): small pages inside her own window, so it needs
 * nothing from the system. Escape, or a press outside, closes it. */

type Page = "main" | "dance" | "act" | "mood" | "play" | "switch";
const VOLUMES = [20, 40, 60, 80, 100] as const;

export function PetMenu(props: {
  at: { x: number; y: number };
  character: PetId;
  sound: boolean;
  volume: number;
  onClose: () => void;
  onOpen: () => void;
  onGrowth: () => void;
  growth: PetGrowth;
  onMotion: (id: MotionId) => void;
  onParty: () => void;
  onGame: () => void;
  onStroll: () => void;
  onSound: () => void;
  onVolume: (v: number) => void;
  onQuiet: () => void;
  onHide: () => void;
  onSwitch: (pet: PetId) => void;
  onTalk: () => void;
}) {
  const { at, character, sound, volume, onClose } = props;
  const [page, setPage] = useState<Page>("main");
  const [place, setPlace] = useState(at);
  const box = useRef<HTMLDivElement>(null);

  // It stays inside the small window: moved back once its size is known.
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const x = Math.max(4, Math.min(at.x, window.innerWidth - el.offsetWidth - 4));
    const y = Math.max(4, Math.min(at.y, window.innerHeight - el.offsetHeight - 4));
    setPlace({ x, y });
  }, [at, page, sound]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    const onDown = (e: PointerEvent) => {
      if (!(e.target as Element).closest(".context-menu")) onClose();
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("pointerdown", onDown);
    window.addEventListener("blur", onClose);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("pointerdown", onDown);
      window.removeEventListener("blur", onClose);
    };
  }, [onClose]);

  const item = (label: string, run: () => void, gap = false) => (
    <button
      className={gap ? "context-item has-gap" : "context-item"}
      type="button"
      role="menuitem"
      onClick={() => {
        onClose();
        run();
      }}
    >
      {label}
    </button>
  );
  const into = (to: Page, gap = false) => (
    <button className={gap ? "context-item has-gap" : "context-item"} type="button" role="menuitem" aria-haspopup="menu" onClick={() => setPage(to)}>
      {t(`pet.menu.${to}`)} <span aria-hidden="true">›</span>
    </button>
  );
  const back = (
    <button className="context-item" type="button" role="menuitem" onClick={() => setPage("main")}>
      <span aria-hidden="true">‹</span> {t("pet.menu.back")}
    </button>
  );
  const list = (kind: Kind) =>
    motionsOf(kind)
      .filter((id) => props.growth.motions.includes(id) && canPlay(id, { character, learned: props.growth.learned, learns: props.growth.learns }))
      .map((id) => <span key={id}>{item(t(`pet.motion.${id}`), () => props.onMotion(id))}</span>);
  const shown = (kind: Kind) => {
    const all = list(kind);
    return all.length ? <div className="pet-menu-grid">{all}</div> : <p className="muted small pet-menu-note">{t("pet.menu.nothingYet")}</p>;
  };

  return (
    <div ref={box} className="context-menu pet-menu" role="menu" style={{ left: place.x, top: place.y }}>
      {page === "main" && (
        <>
          {item(t("pet.menu.talk"), props.onTalk)}
          {item(t("pet.menu.open"), props.onOpen)}
          {item(t("pet.menu.companion"), props.onGrowth)}
          {into("dance", true)}
          {into("act")}
          {into("mood")}
          {into("play")}
          {item(t(sound ? "pet.menu.soundOff" : "pet.menu.soundOn"), props.onSound, true)}
          {sound && (
            <div className="segmented" role="radiogroup" aria-label={t("pet.menu.volume")}>
              {VOLUMES.map((v) => (
                <button key={v} type="button" role="radio" aria-checked={volume === v} onClick={() => props.onVolume(v)}>
                  {v}
                </button>
              ))}
            </div>
          )}
          {item(t("pet.menu.quiet"), props.onQuiet)}
          {into("switch", true)}
          {/* Last, on its own (owner, 2026-11-27): the way to put the pet away. */}
          {item(t("pet.menu.hide"), props.onHide, true)}
        </>
      )}
      {page === "dance" && (
        <>
          {back}
          {item(t("pet.menu.party"), props.onParty)}
          {shown("dance")}
        </>
      )}
      {(page === "act" || page === "mood") && (
        <>
          {back}
          {shown(page)}
        </>
      )}
      {page === "switch" && (
        <>
          {back}
          {PETS.filter((p) => p !== character).map((p) => (
            <span key={p}>{item(t("pet.menu.switchTo", { name: t(`petSettings.character.${p}`) }), () => props.onSwitch(p))}</span>
          ))}
        </>
      )}
      {page === "play" && (
        <>
          {back}
          {item(t("pet.menu.rps"), props.onGame)}
          {item(t("pet.menu.tea"), () => props.onMotion("tea"))}
          {item(t("pet.menu.stroll"), props.onStroll)}
          {item(t("pet.motion.peekaboo"), () => props.onMotion("peekaboo"))}
          {item(t("pet.motion.magic"), () => props.onMotion("magic"))}
        </>
      )}
    </div>
  );
}

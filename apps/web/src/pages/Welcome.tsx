import { openCourseWindow } from "../components/CourseList";
import { NewCourse } from "../components/SelfCourse";
import { useState } from "react";
import { api, inShell } from "../api";
import { t } from "../i18n";
import { CanvasWindowLogin } from "../components/CanvasWindowLogin";
import { DefaultLanguage } from "../components/DefaultLanguage";
import { FirstSync } from "../components/FirstSync";
import { useData } from "../useData";
import { ApiRow } from "./Settings";

const STEPS = ["ai", "canvas", "trigger", "done"] as const;

/** First run, at most four steps, no typing except pasting a URL and a secret
 * (REQUIREMENTS §8.3). */
export function WelcomePage({ onDone }: { onDone: () => void }) {
  const [step, setStep] = useState(0);
  const [canvas, setCanvas] = useState(false); // connected, or the login window is open
  const name = STEPS[step]!;
  return (
    <div className="welcome">
      <img className="welcome-icon" src="/app-icon.png" alt="" width={88} height={88} />
      <ol className="welcome-steps" aria-label={t("welcome.step", { n: step + 1, total: STEPS.length })}>
        {STEPS.map((s, i) => (
          <li key={s} className={i === step ? "is-current" : i < step ? "is-done" : undefined} />
        ))}
      </ol>
      <h1>{t(`welcome.${name}.title`)}</h1>
      <div className="welcome-body">
        {name === "ai" && (
          <div className="stack">
            <LanguageChoice />
            <AiStep next={() => setStep(1)} />
          </div>
        )}
        {/* Without Canvas there are no assignments to trigger: straight to the end (2026-11-26). */}
        {name === "canvas" && <CanvasStep next={(asked) => (setCanvas(asked), setStep(asked ? 2 : 3))} />}
        {name === "trigger" && <TriggerStep next={() => setStep(3)} />}
        {name === "done" && <DoneStep canvas={canvas} finish={() => void api.updateSettings({ onboarded: true }).then(onDone)} />}
      </div>
    </div>
  );
}

function LanguageChoice() {
  const { data, reload } = useData(api.settings, []);
  if (!data) return null;
  return (
    <div className="card">
      <DefaultLanguage value={data.ui.default_language} onChanged={reload} />
    </div>
  );
}

/** Last step. With Canvas connected, the first download is explained and started here
 * (REQUIREMENTS §8.3); Today then shows how far it is. */
function DoneStep({ canvas, finish }: { canvas: boolean; finish: () => void }) {
  return (
    <div className="stack">
      <p className="muted">{t("welcome.done.body")}</p>
      {canvas ? (
        <FirstSync onLater={finish} onStarted={finish} />
      ) : (
        <>
          {/* No Canvas: start with a course of one's own (REQUIREMENTS §8.3, 2026-11-26). */}
          <NewCourse
            onMade={(id) => {
              openCourseWindow(id);
              finish();
            }}
          />
          <button className="button button-large" type="button" onClick={finish}>
            {t("welcome.done.go")}
          </button>
        </>
      )}
    </div>
  );
}

function AiStep({ next }: { next: () => void }) {
  const { data, reload } = useData(api.backends, []);
  if (!data) return <p className="loading">{t("loading")}</p>;
  const usable = data.filter((b) => b.installed && b.logged_in);
  // Settings cannot be reached from here, so a service gets its key on the spot.
  const programs = data.filter((b) => !b.api);
  const services = data.filter((b) => b.api);
  return (
    <div className="stack">
      {programs.map((b) => (
        <div key={b.name} className="card">
          <div className="card-row">
            <strong>{b.name}</strong>
            <span className={b.logged_in ? "status status-done" : "attention"}>
              {!b.installed ? t("welcome.ai.missing") : b.logged_in ? t("welcome.ai.ready") : t("welcome.ai.loginNeeded")}
            </span>
          </div>
          {b.detail && <span className="muted small">{b.detail}</span>}
        </div>
      ))}
      <div className="card">
        <strong>{t("ai.title")}</strong>
        <p className="muted small">{t("welcome.ai.orKey")}</p>
        {services.map((b) => (
          <ApiRow key={b.name} b={b} reload={reload} />
        ))}
      </div>
      {usable.length === 0 && <p className="muted">{t("welcome.ai.none")}</p>}
      <div className="card-row">
        <button className="button button-primary button-large" type="button" disabled={usable.length === 0} onClick={next}>
          {t("welcome.next")}
        </button>
        {usable.length === 0 && (
          <button className="button" type="button" onClick={next}>
            {t("welcome.skip")}
          </button>
        )}
      </div>
    </div>
  );
}

function CanvasStep({ next }: { next: (asked: boolean) => void }) {
  const [url, setUrl] = useState("");
  const [auth, setAuth] = useState<"cookie" | "token">("cookie");
  const [secret, setSecret] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const connect = async () => {
    try {
      await api.updateSettings({ "canvas.base_url": url, "canvas.auth": auth });
      const r = await api.canvasLogin(secret);
      setSecret("");
      setMessage(t("settings.loginOk", { n: r.courses }));
      next(true);
    } catch (e) {
      setSecret("");
      setMessage(t("error.generic", { detail: e instanceof Error ? e.message : String(e) }));
    }
  };
  return (
    <div className="stack">
      <p className="muted">{t("welcome.canvas.body")}</p>
      <p className="notice small">{t("welcome.canvas.optional")}</p>
      <label className="field">
        {t("settings.canvasUrl")}
        <input className="input" type="url" value={url} placeholder="https://school.instructure.com" onChange={(e) => setUrl(e.target.value)} />
      </label>
      <fieldset className="field">
        <legend>{t("settings.auth")}</legend>
        {(["cookie", "token"] as const).map((a) => (
          <label key={a}>
            <input type="radio" name="auth" checked={auth === a} onChange={() => setAuth(a)} /> {t(`settings.auth.${a}`)}
          </label>
        ))}
      </fieldset>
      <CanvasWindowLogin url={url} onStarted={() => next(true)} />
      <details className="paste" open={!inShell()}>
        <summary>{t("login.paste.summary")}</summary>
      <label className="field">
        {t("settings.secret")}
        <input className="input mono" type="password" autoComplete="off" value={secret} onChange={(e) => setSecret(e.target.value)} />
        <span className="muted small">{t("settings.secretHint")}</span>
      </label>
      </details>
      {message && <p role="status">{message}</p>}
      <div className="card-row">
        <button className="button button-primary" type="button" disabled={!url || !secret} onClick={() => void connect()}>
          {t("settings.login")}
        </button>
        <button className="button" type="button" onClick={() => next(false)}>
          {t("welcome.skip")}
        </button>
      </div>
    </div>
  );
}

function TriggerStep({ next }: { next: () => void }) {
  const [trigger, setTrigger] = useState<"ask" | "manual">("ask");
  return (
    <div className="stack">
      <fieldset className="field">
        {(["ask", "manual"] as const).map((v) => (
          <label key={v}>
            <input type="radio" name="trigger" checked={trigger === v} onChange={() => setTrigger(v)} /> {t(`settings.trigger.${v}`)}
          </label>
        ))}
      </fieldset>
      <p className="muted small">{t("welcome.trigger.note")}</p>
      <div>
        <button className="button button-primary button-large" type="button" onClick={() => void api.updateSettings({ trigger }).then(next)}>
          {t("welcome.next")}
        </button>
      </div>
    </div>
  );
}

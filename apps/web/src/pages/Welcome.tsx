import { useState } from "react";
import { api, inShell } from "../api";
import { t } from "../i18n";
import { CanvasWindowLogin } from "../components/CanvasWindowLogin";
import { useData } from "../useData";
import { ApiRow } from "./Settings";

const STEPS = ["ai", "canvas", "trigger", "done"] as const;

/** First run, at most four steps, no typing except pasting a URL and a secret
 * (REQUIREMENTS §8.3). */
export function WelcomePage({ onDone }: { onDone: () => void }) {
  const [step, setStep] = useState(0);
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
        {name === "ai" && <AiStep next={() => setStep(1)} />}
        {name === "canvas" && <CanvasStep next={() => setStep(2)} />}
        {name === "trigger" && <TriggerStep next={() => setStep(3)} />}
        {name === "done" && (
          <div className="stack">
            <p className="muted">{t("welcome.done.body")}</p>
            <button
              className="button button-primary button-large"
              type="button"
              onClick={() => void api.updateSettings({ onboarded: true }).then(onDone)}
            >
              {t("welcome.done.go")}
            </button>
          </div>
        )}
      </div>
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
      <div>
        <button className="button button-primary button-large" type="button" disabled={usable.length === 0} onClick={next}>
          {t("welcome.next")}
        </button>
      </div>
    </div>
  );
}

function CanvasStep({ next }: { next: () => void }) {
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
      next();
    } catch (e) {
      setSecret("");
      setMessage(t("error.generic", { detail: e instanceof Error ? e.message : String(e) }));
    }
  };
  return (
    <div className="stack">
      <p className="muted">{t("welcome.canvas.body")}</p>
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
      <CanvasWindowLogin url={url} onStarted={next} />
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
        <button className="button" type="button" onClick={next}>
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

import { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "../api";
import { t } from "../i18n";
import { qrPath } from "../qr";
import { useData } from "../useData";

/** "手机练题" (REQUIREMENTS §4.14): opens a short-lived local link, shows it as a code to
 * scan, and offers a file for networks that keep devices apart. */
export function PhoneButton() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button className="button" type="button" onClick={() => setOpen(true)}>
        {t("phone.button")}
      </button>
      {open && createPortal(<PhoneDialog onClose={() => setOpen(false)} />, document.body)}
    </>
  );
}

function PhoneDialog({ onClose }: { onClose: () => void }) {
  const { data, reload } = useData(api.phone, []);
  const [problem, setProblem] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const fail = (e: unknown) => setProblem(t("error.generic", { detail: e instanceof Error ? e.message : String(e) }));

  useEffect(() => {
    api.phoneStart().then(reload, fail);
    const timer = window.setInterval(reload, 1500); // the address changes with the network
    return () => {
      window.clearInterval(timer);
      void api.phoneStop().catch(() => undefined);
    };
  }, [reload]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [onClose]);

  const url = data?.open ? (data.url ?? "") : "";
  const code = useMemo(() => (url ? qrPath(url) : null), [url]);
  const got = data?.devices?.[data.devices.length - 1];
  return (
    <div className="phone-veil" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <section className="card phone-dialog stack" role="dialog" aria-modal="true" aria-labelledby="phone-title">
        <div className="card-row">
          <h2 id="phone-title">{t("phone.title")}</h2>
          <button className="button" type="button" autoFocus onClick={onClose}>
            {t("phone.close")}
          </button>
        </div>
        <p className="muted">{t("phone.body")}</p>
        {got ? (
          <p className="notice" role="status">
            {t("phone.got", { device: got.name || t("phone.aPhone"), n: data?.questions ?? 0 })}
          </p>
        ) : (
          <div className="phone-code" aria-live="polite">
            {code ? (
              <svg viewBox={`0 0 ${code.size} ${code.size}`} role="img" aria-label={t("phone.codeLabel")} shapeRendering="crispEdges">
                <rect width={code.size} height={code.size} className="phone-code-ground" />
                <path d={code.path} className="phone-code-ink" />
              </svg>
            ) : (
              <p className="muted">{data && data.open && !url ? t("phone.noNetwork") : t("loading")}</p>
            )}
            {data?.open && (
              <span className="muted small">{t("phone.counts", { n: data.questions ?? 0, courses: data.courses ?? 0 })}</span>
            )}
          </div>
        )}
        {problem && <p className="attention">{problem}</p>}
        <details>
          <summary>{t("phone.trouble")}</summary>
          <ol className="first-sync-list">
            <li>{t("phone.sameWifi")}</li>
            {data?.firewall === "unknown" && (
              <li>
                {t("phone.firewall")}{" "}
                <button className="button" type="button" onClick={() => void api.phoneFirewall().then(reload, fail)}>
                  {t("phone.firewallAllow")}
                </button>
              </li>
            )}
            <li>{t("phone.hotspot")}</li>
            <li>
              {t("phone.file")}{" "}
              <button className="button" type="button" onClick={() => void api.phoneExport().then((r) => setSaved(r.path), fail)}>
                {t("phone.fileSave")}
              </button>
              {saved && <span className="muted mono small"> {saved}</span>}
            </li>
          </ol>
        </details>
        <p className="muted small">{t("phone.privacy")}</p>
      </section>
    </div>
  );
}

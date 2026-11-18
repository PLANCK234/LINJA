import { useEffect, useState } from "react";
import { api } from "../api";
import { OpenFolder } from "../components/OpenFolder";
import { Rich } from "../components/Rich";
import { t } from "../i18n";
import { activate, closeTab, kindOf, onViewerChange, viewerState, type ViewTab } from "../viewer";

/** Files in tabs, like a browser (owner, 2026-11-17): PDF, images, Markdown and
 * notebooks (with maths), Word as text, code. Everything stays inside LINJA. */
export function ViewerPage() {
  const [, setTick] = useState(0);
  useEffect(() => {
    return onViewerChange(() => setTick((n) => n + 1));
  }, []);
  const { tabs, active } = viewerState();
  const current = tabs.find((x) => x.key === active) ?? tabs[0];

  if (tabs.length === 0) return <p className="muted section">{t("viewer.empty")}</p>;
  return (
    <div className="viewer">
      <div className="viewer-tabs" role="tablist">
        {tabs.map((tab) => (
          <div key={tab.key} className={`viewer-tab${tab.key === current?.key ? " is-active" : ""}`} role="tab" aria-selected={tab.key === current?.key}>
            <button type="button" className="viewer-tab-title" title={tab.title} onClick={() => activate(tab.key)}>
              <span className={`file-dot file-${kindOf(tab.title)}`} aria-hidden="true" />
              {tab.title}
            </button>
            <button type="button" className="viewer-tab-close" aria-label={t("viewer.close", { name: tab.title })} onClick={() => closeTab(tab.key)}>
              ×
            </button>
          </div>
        ))}
      </div>
      {current && <Pane key={current.key} tab={current} />}
    </div>
  );
}

function Pane({ tab }: { tab: ViewTab }) {
  const kind = kindOf(tab.title);
  const [blobUrl, setBlobUrl] = useState<string | null>(null);
  const [text, setText] = useState<{ text: string; format: string } | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let url: string | null = null;
    if (kind === "pdf" || kind === "image") {
      api
        .viewBlob(tab.src)
        .then((u) => {
          url = u;
          setBlobUrl(u);
        })
        .catch(() => setFailed(true));
    } else if (kind !== "none") {
      api.viewText(tab.src).then(setText, () => setFailed(true));
    }
    return () => {
      if (url) URL.revokeObjectURL(url);
    };
  }, [tab.key, kind]);

  const reveal =
    tab.src.kind === "library" ? <OpenFolder kind="library" id={tab.src.id} /> : <OpenFolder kind="assignment" id={tab.src.id} area={tab.src.area} />;

  return (
    <div className="viewer-pane">
      <div className="viewer-bar">
        <span className="muted small">{tab.title}</span>
        {reveal}
      </div>
      {failed ? (
        <p className="muted">{t("viewer.failed")}</p>
      ) : kind === "none" ? (
        <p className="muted">{t("viewer.unsupported")}</p>
      ) : kind === "pdf" ? (
        blobUrl ? <iframe className="viewer-frame" src={blobUrl} title={tab.title} /> : <p className="loading">{t("loading")}</p>
      ) : kind === "image" ? (
        blobUrl ? <img className="viewer-image" src={blobUrl} alt={tab.title} /> : <p className="loading">{t("loading")}</p>
      ) : !text ? (
        <p className="loading">{t("loading")}</p>
      ) : text.format === "markdown" ? (
        <article className="viewer-doc">
          <Rich text={text.text} />
        </article>
      ) : text.format === "code" ? (
        <pre className="viewer-code">{text.text}</pre>
      ) : (
        <article className="viewer-doc viewer-plain">{text.text}</article>
      )}
    </div>
  );
}

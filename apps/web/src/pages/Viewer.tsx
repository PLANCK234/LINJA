import { useEffect, useState } from "react";
import { FileView } from "../components/FileView";
import { OpenFolder } from "../components/OpenFolder";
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
  const reveal =
    tab.src.kind === "library" ? <OpenFolder kind="library" id={tab.src.id} /> : <OpenFolder kind="assignment" id={tab.src.id} area={tab.src.area} path={tab.src.path} />;
  return (
    <div className="viewer-pane">
      <div className="viewer-bar">
        <span className="muted small">{tab.title}</span>
        {reveal}
      </div>
      <FileView src={tab.src} name={tab.title} />
    </div>
  );
}

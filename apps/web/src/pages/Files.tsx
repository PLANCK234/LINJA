import { api } from "../api";
import { OpenFolder } from "../components/OpenFolder";
import { OriginTag } from "../components/Status";
import { localTime, t } from "../i18n";
import { useData } from "../useData";
import { Feedback } from "./Feedback";

/** "文件": where every archived version is, who made it, which one it is (DESIGN.md §5). */
export function FilesPage() {
  const { data, error, authError } = useData(api.files, []);
  if (!data) return <Feedback error={error} authError={authError} />;
  return (
    <div>
      <h1>{t("files.title")}</h1>
      {data.length === 0 ? (
        <p className="muted section">{t("files.empty")}</p>
      ) : (
        <div className="group section">
          {data.map((f) => (
            <div key={f.id} className="row files-row">
              <a className="row-main" href={`#/assignments/${f.assignment_id}`}>
                <span>{f.title}</span>
                <span className="row-meta">
                  {f.course_code} · {t("files.count", { n: f.manifest.length })} · {localTime(f.created_at)}
                </span>
                <span className="row-meta mono">{f.path}</span>
              </a>
              <span className="row-end">
                <OriginTag origin={f.origin} /> {t("detail.version", { n: f.version })}
                {f.is_candidate ? ` · ${t("detail.isCandidate")}` : ""}
                <OpenFolder kind="version" id={f.id} />
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

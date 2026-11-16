import { api } from "../api";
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
        <ul className="list section">
          {data.map((f) => (
            <li key={f.id} className="card">
              <div className="card-row">
                <a href={`#/assignments/${f.assignment_id}`}>
                  {f.course_code} {f.title}
                </a>
                <span>
                  <OriginTag origin={f.origin} /> {t("detail.version", { n: f.version })}
                  {f.is_candidate ? ` · ${t("detail.isCandidate")}` : ""}
                </span>
              </div>
              <span className="muted mono small">{f.path}</span>
              <span className="muted small">
                {t("files.count", { n: f.manifest.length })} · {localTime(f.created_at)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

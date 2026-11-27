import { useEffect, useState } from "react";
import { api } from "../api";
import { t } from "../i18n";
import { kindOf, type ViewSource } from "../viewer";
import { OpenFolder } from "./OpenFolder";
import { Rich } from "./Rich";

/** One file shown inside LINJA by what it really is (REQUIREMENTS §4.9, owner 2026-11-23):
 * PDF (at a page), images, Markdown and notebooks with maths, Word and text, code. `name`
 * carries the real extension: a library file's title ("课程大纲") may have none. */
export function FileView({ src, name, page = 1 }: { src: ViewSource; name: string; page?: number }) {
  const kind = kindOf(name);
  const [blobUrl, setBlobUrl] = useState<string | null>(null);
  const [text, setText] = useState<{ text: string; format: string } | null>(null);
  const [failed, setFailed] = useState(false);
  const key = src.kind === "library" ? `lib:${src.id}` : `a:${src.id}:${src.area}:${src.path}`;

  useEffect(() => {
    let url: string | null = null;
    setBlobUrl(null);
    setText(null);
    setFailed(false);
    if (kind === "pdf" || kind === "image") {
      api
        .viewBlob(src)
        .then((u) => {
          url = u;
          setBlobUrl(u);
        })
        .catch(() => setFailed(true));
    } else if (kind !== "none") {
      api.viewText(src).then(setText, () => setFailed(true));
    } else if (src.kind === "library") {
      // No known type: the text LINJA extracted when it synced the file, if any.
      api.libraryPreview(src.id).then(
        (p) => (p.text.trim() ? setText({ text: p.text, format: "plain" }) : setFailed(true)),
        () => setFailed(true),
      );
    }
    return () => {
      if (url) URL.revokeObjectURL(url);
    };
    // The source is identified by its key; a new object for the same file changes nothing.
  }, [key, kind]);

  const reveal = src.kind === "library" ? <OpenFolder kind="library" id={src.id} /> : <OpenFolder kind="assignment" id={src.id} area={src.area} path={src.path} />;
  if (failed)
    return (
      <div className="file-view-note stack stack-tight">
        <p className="muted">{t("viewer.failed")}</p>
        {reveal}
      </div>
    );
  if (kind === "none" && !(src.kind === "library" && (text || !failed)))
    return (
      <div className="file-view-note stack stack-tight">
        <p className="muted">{t("viewer.unsupported")}</p>
        {reveal}
      </div>
    );
  if (kind === "pdf")
    return blobUrl ? (
      <iframe className="viewer-frame" src={page > 1 ? `${blobUrl}#page=${page}` : blobUrl} title={name} />
    ) : (
      <p className="loading">{t("loading")}</p>
    );
  if (kind === "image") return blobUrl ? <img className="viewer-image" src={blobUrl} alt={name} /> : <p className="loading">{t("loading")}</p>;
  if (!text) return <p className="loading">{t("loading")}</p>;
  if (text.format === "markdown")
    return (
      <article className="viewer-doc">
        <Rich text={text.text} />
      </article>
    );
  if (text.format === "code") return <pre className="viewer-code">{text.text}</pre>;
  return <article className="viewer-doc viewer-plain">{text.text}</article>;
}

import ReactMarkdown from "react-markdown";
import rehypeKatex from "rehype-katex";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import type { Spans } from "../api";

/* Markdown with maths, like an AI chat window (owner, 2026-11-17): $...$ and $$...$$
 * are typeset by KaTeX; tables, lists and code render as such. Raw HTML in the text
 * is never rendered (react-markdown's default), which matters because assignment
 * text and AI output are untrusted. */

const OPEN = "";
const CLOSE = "";
// **bold**, marked before markdown parsing (see strongMarkers).
const BOLD_OPEN = "";
const BOLD_CLOSE = "";

type HastNode = { type: string; value?: string; tagName?: string; properties?: Record<string, unknown>; children?: HastNode[] };

/** Turns the private-use markers around **bold** into <strong>. Done here, not by the
 * markdown parser: CommonMark does not close `**` that follows punctuation and is
 * followed by a letter, which is exactly "**课程大纲：**内容" in Chinese text. */
function rehypeBold() {
  const walk = (node: HastNode): void => {
    if (!node.children) return;
    const out: HastNode[] = [];
    for (const child of node.children) {
      if (child.type === "text" && child.value && child.value.includes(BOLD_OPEN)) {
        let bold = false;
        for (const part of child.value.split(/([])/)) {
          if (part === BOLD_OPEN) bold = true;
          else if (part === BOLD_CLOSE) bold = false;
          else if (part)
            out.push(bold ? { type: "element", tagName: "strong", properties: {}, children: [{ type: "text", value: part }] } : { type: "text", value: part });
        }
        continue;
      }
      walk(child);
      out.push(child);
    }
    node.children = out;
  };
  return (tree: HastNode) => walk(tree);
}

/** `**x**` on one line, outside code and maths, becomes marker-wrapped text. A bold
 * span that the parser would close anyway is caught here too, so both agree. */
export function strongMarkers(text: string): string {
  return text
    .split(/(```[\s\S]*?```|`[^`\n]*`|\$\$[\s\S]+?\$\$|\$[^$\n]+?\$)/)
    .map((part, i) =>
      i % 2 === 1 ? part : part.replace(/\*\*(?=\S)([^*\n]*?\S)\*\*/g, (_, inner: string) => BOLD_OPEN + inner + BOLD_CLOSE),
    )
    .join("");
}

/** Turns the private-use markers placed around highlighted spans into <mark>. */
function rehypeHighlighter() {
  const walk = (node: HastNode, inMath: boolean): void => {
    if (!node.children) return;
    const math = inMath || (node.properties?.className as string[] | undefined)?.some((c) => String(c).startsWith("katex")) === true;
    const out: HastNode[] = [];
    for (const child of node.children) {
      if (child.type === "text" && child.value && (child.value.includes(OPEN) || child.value.includes(CLOSE))) {
        if (math) {
          out.push({ ...child, value: child.value.replaceAll(OPEN, "").replaceAll(CLOSE, "") });
          continue;
        }
        let marked = false;
        for (const part of child.value.split(/([])/)) {
          if (part === OPEN) marked = true;
          else if (part === CLOSE) marked = false;
          else if (part)
            out.push(marked ? { type: "element", tagName: "mark", properties: { className: ["hl"] }, children: [{ type: "text", value: part }] } : { type: "text", value: part });
        }
        continue;
      }
      walk(child, math);
      out.push(child);
    }
    node.children = out;
  };
  return (tree: HastNode) => walk(tree, false);
}

/** Inside one formula: what AI output often gets wrong, made typesettable (owner,
 * 2026-11-23: formulas did not render).
 * - A fill-in blank written in the formula ("Z=\text{____}") is not TeX: it becomes a line.
 * - JSON escapes that ate a backslash ("\to" read as a tab and "o") are put back. */
export function repairTex(tex: string): string {
  return tex
    .replace(/\\text\{\s*[_＿]{2,}\s*\}|_{3,}|＿{2,}/g, "\\underline{\\hspace{2em}}")
    .replace(/\t(?=[a-zA-Z])/g, "\\t")
    .replace(/\f(?=[a-zA-Z])/g, "\\f")
    .replace(/\x08(?=[a-zA-Z])/g, "\\b")
    .replace(/\r(?=[a-zA-Z])/g, "\\r")
    // "\a" read as a bell: the "a" is gone from "\alpha", but not where the bell stands for "\" alone.
    .replace(/\x07(?=(?:lpha|pprox|ngle|st|symp|rg|leph|malg)(?![a-zA-Z]))/g, "\\a")
    .replace(/\x07/g, "\\")
    // A backslash lost to a NUL character: "\to" alone, otherwise the command it began.
    .replace(/\0o(?![a-zA-Z])/g, "\\to")
    .replace(/\0/g, "\\");
}

/** A reference answer that is bare TeX ("\mathbb R_{\ge0}") with no $ around it. */
export function asMath(text: string): string {
  if (text.includes("$") || !/\\[a-zA-Z]+/.test(text) || /[一-鿿]/.test(text)) return text;
  return `$${text}$`;
}

/** AI output often writes maths as \\( ... \\) and \\[ ... \\]; remark-math reads $ ... $
 * and $$ ... $$. Code (fenced or inline) is left untouched. */
export function normalizeMath(text: string): string {
  return text
    .split(/(```[\s\S]*?```|`[^`\n]*`)/)
    .map((part, i) =>
      i % 2 === 1
        ? part
        : part
            .replace(/\\\[([\s\S]+?)\\\]/g, (_, m: string) => `\n$$\n${m.trim()}\n$$\n`)
            .replace(/\\\(([\s\S]+?)\\\)/g, (_, m: string) => `$${m.trim()}$`)
            // "$$ ... $$" alone on a line is display maths. The parser treats $$ as display
            // only on lines of their own, so AI output rendered inline and wrapped mid-formula.
            .replace(/^[ \t]*\$\$([^\n]+?)\$\$[ \t]*$/gm, (_, m: string) => `$$\n${m.trim()}\n$$`)
            .replace(/\$\$([\s\S]+?)\$\$|\$([^$\n]+?)\$/g, (whole: string, display?: string, inline?: string) =>
              display !== undefined ? `$$${repairTex(display)}$$` : inline !== undefined ? `$${repairTex(inline)}$` : whole,
            ),
    )
    .join("");
}

/** Wrap highlight spans in markers. Spans that would cut through a $...$ formula are
 * moved outside it, so maths always stays intact. */
function withMarkers(text: string, spans: Spans): string {
  if (!spans.length) return text;
  const inMath = new Array<boolean>(text.length + 1).fill(false);
  const math = /\$\$[\s\S]+?\$\$|\$[^$\n]+?\$/g;
  for (let m = math.exec(text); m; m = math.exec(text)) for (let i = m.index; i < m.index + m[0].length; i++) inMath[i] = true;
  let out = "";
  let at = 0;
  for (const [s, e] of spans) {
    if (s < at || inMath[s] || inMath[Math.max(s, e - 1)]) continue;
    out += text.slice(at, s) + OPEN + text.slice(s, e) + CLOSE;
    at = e;
  }
  return out + text.slice(at);
}

export function Rich({ text, spans = [], className = "" }: { text: string; spans?: Spans; className?: string }) {
  return (
    <div className={`rich ${className}`}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm, remarkMath]}
        rehypePlugins={[rehypeKatex, rehypeHighlighter, rehypeBold]}
        components={{
          a: ({ href, children }) => (
            <a href={href} target="_blank" rel="noreferrer noopener">
              {children}
            </a>
          ),
        }}
      >
        {strongMarkers(normalizeMath(withMarkers(text, spans)))}
      </ReactMarkdown>
    </div>
  );
}

/** One line of AI text inside other text (a TODO, a pet bubble, a review item): the same
 * markdown and maths, without block spacing. */
export function RichInline({ text }: { text: string }) {
  return (
    <span className="rich rich-inline">
      <ReactMarkdown
        remarkPlugins={[remarkGfm, remarkMath]}
        rehypePlugins={[rehypeKatex, rehypeBold]}
        components={{
          p: ({ children }) => <>{children}</>,
          a: ({ href, children }) => (
            <a href={href} target="_blank" rel="noreferrer noopener">
              {children}
            </a>
          ),
        }}
      >
        {strongMarkers(normalizeMath(text))}
      </ReactMarkdown>
    </span>
  );
}

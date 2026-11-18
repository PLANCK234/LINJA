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

type HastNode = { type: string; value?: string; tagName?: string; properties?: Record<string, unknown>; children?: HastNode[] };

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
            .replace(/\\\(([\s\S]+?)\\\)/g, (_, m: string) => `$${m.trim()}$`),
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
        rehypePlugins={[rehypeKatex, rehypeHighlighter]}
        components={{
          a: ({ href, children }) => (
            <a href={href} target="_blank" rel="noreferrer noopener">
              {children}
            </a>
          ),
        }}
      >
        {normalizeMath(withMarkers(text, spans))}
      </ReactMarkdown>
    </div>
  );
}

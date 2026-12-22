/**
 * A tiny, safe subset of Markdown for agent answers: paragraphs, line breaks, bullet and numbered
 * lists, short headings, **bold** and `code`. It returns plain data that React renders as text
 * nodes, so nothing in an answer is ever interpreted as HTML.
 */
export type Inline = { kind: "text" | "strong" | "code"; text: string } | { kind: "br" };
export type TextBlock = { kind: "p"; inlines: Inline[] } | { kind: "h"; inlines: Inline[] };
export type ListBlock = { kind: "ul"; items: Inline[][] } | { kind: "ol"; items: Inline[][] };
export type Block = TextBlock | ListBlock;

const MAX_CHARS = 20_000;
const BULLET = /^\s*[-*•]\s+(.*)$/u;
const NUMBERED = /^\s*\d{1,3}[.)]\s+(.*)$/u;
const HEADING = /^\s*#{1,4}\s+(.*)$/u;
const TOKEN = /(\*\*[^*\n]+?\*\*|`[^`\n]+?`)/u;

export function parseInline(line: string): Inline[] {
  const out: Inline[] = [];
  for (const part of line.split(TOKEN)) {
    if (!part) continue;
    if (part.length > 4 && part.startsWith("**") && part.endsWith("**")) out.push({ kind: "strong", text: part.slice(2, -2) });
    else if (part.length > 2 && part.startsWith("`") && part.endsWith("`")) out.push({ kind: "code", text: part.slice(1, -1) });
    else out.push({ kind: "text", text: part });
  }
  return out;
}

export function parseRichText(source: string): Block[] {
  const lines = source.slice(0, MAX_CHARS).replace(/\r\n?/gu, "\n").split("\n");
  const blocks: Block[] = [];
  let paragraph: string[] = [];
  const flush = () => {
    if (!paragraph.length) return;
    const inlines: Inline[] = [];
    paragraph.forEach((line, i) => { if (i) inlines.push({ kind: "br" }); inlines.push(...parseInline(line)); });
    blocks.push({ kind: "p", inlines });
    paragraph = [];
  };
  for (const line of lines) {
    const bullet = BULLET.exec(line); const numbered = bullet ? null : NUMBERED.exec(line); const heading = HEADING.exec(line);
    if (bullet || numbered) {
      flush();
      const kind = bullet ? "ul" : "ol";
      const item = parseInline((bullet ?? numbered)![1]);
      const last = blocks[blocks.length - 1];
      if (last && last.kind === kind) (last as ListBlock).items.push(item); else blocks.push({ kind, items: [item] } as ListBlock);
    } else if (heading) {
      flush(); blocks.push({ kind: "h", inlines: parseInline(heading[1]) });
    } else if (line.trim() === "") {
      flush();
    } else {
      paragraph.push(line.trim());
    }
  }
  flush();
  return blocks;
}

/** Text revealed after `step` of `steps` reveal frames, cut on a word boundary. */
export function revealSlice(text: string, step: number, steps: number): string {
  if (step >= steps) return text;
  const target = Math.ceil((text.length * Math.max(step, 0)) / steps);
  if (target === 0) return "";
  const space = text.indexOf(" ", target);
  return space === -1 ? text : text.slice(0, space);
}

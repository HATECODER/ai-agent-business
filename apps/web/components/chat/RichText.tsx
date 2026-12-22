import type { Block, Inline, TextBlock } from "@/lib/richtext";
import { parseRichText } from "@/lib/richtext";

function Inlines({ items }: { items: Inline[] }) {
  return <>{items.map((item, i) => item.kind === "br" ? <br key={i} />
    : item.kind === "strong" ? <strong key={i}>{item.text}</strong>
    : item.kind === "code" ? <code key={i}>{item.text}</code>
    : <span key={i}>{item.text}</span>)}</>;
}

function BlockView({ block }: { block: Block }) {
  if (block.kind === "ul" || block.kind === "ol") {
    const items = block.items.map((item, j) => <li key={j}><Inlines items={item} /></li>);
    return block.kind === "ul" ? <ul>{items}</ul> : <ol>{items}</ol>;
  }
  const text = block as TextBlock;
  return <p className={text.kind === "h" ? "rich-heading" : undefined}><Inlines items={text.inlines} /></p>;
}

/** Renders an answer's safe Markdown subset as React text nodes (never as HTML). */
export function RichText({ text }: { text: string }) {
  return <>{parseRichText(text).map((block, i) => <BlockView key={i} block={block} />)}</>;
}

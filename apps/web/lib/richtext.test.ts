import assert from "node:assert/strict";
import test from "node:test";

import { parseInline, parseRichText, revealSlice } from "./richtext.ts";

test("bold and code become typed inlines; HTML stays plain text", () => {
  assert.deepEqual(parseInline("Stock **low** for `BP-KUR` <script>x</script>"), [
    { kind: "text", text: "Stock " }, { kind: "strong", text: "low" }, { kind: "text", text: " for " },
    { kind: "code", text: "BP-KUR" }, { kind: "text", text: " <script>x</script>" },
  ]);
  assert.deepEqual(parseInline("2 ** 3 and a lone ` tick"), [{ kind: "text", text: "2 ** 3 and a lone ` tick" }]);
});

test("lists, headings and paragraphs are grouped", () => {
  const blocks = parseRichText("## Restock\nThese need stock:\n- Kurti **(2 left)**\n- Saree\n\n1. Order\n2. Approve\nDone");
  assert.deepEqual(blocks.map(b => b.kind), ["h", "p", "ul", "ol", "p"]);
  assert.equal(blocks[2].kind === "ul" && blocks[2].items.length, 2);
  assert.equal(blocks[3].kind === "ol" && blocks[3].items.length, 2);
});

test("lines in one paragraph keep their breaks; Bangla passes through", () => {
  const [p] = parseRichText("প্রথম লাইন\r\nদ্বিতীয় লাইন");
  assert.deepEqual(p, { kind: "p", inlines: [{ kind: "text", text: "প্রথম লাইন" }, { kind: "br" }, { kind: "text", text: "দ্বিতীয় লাইন" }] });
});

test("reveal grows on word boundaries and ends with the full text", () => {
  const text = "Kurti Blue M has 2 left";
  assert.equal(revealSlice(text, 0, 10), "");
  assert.ok(text.startsWith(revealSlice(text, 4, 10)));
  assert.ok(!revealSlice(text, 4, 10).endsWith(" "));
  assert.equal(revealSlice(text, 10, 10), text);
});

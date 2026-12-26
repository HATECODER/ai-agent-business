import assert from "node:assert/strict";
import test from "node:test";

import { QUOTE_KEY_PATTERN, money, orderDiscount, parseDiscount, parseQuote } from "./quotations.ts";

const good = { lead_key: "LD-1A2B3C4D", lines: [{ sku: "S-1", quantity: 2 }] };

test("a quotation request carries products and quantities, never a price", () => {
  assert.deepEqual(parseQuote({ ...good, discount_minor: 5, lines: [{ sku: "S-1", quantity: 2, unit_price_minor: 1 }] }),
    { lead_key: "LD-1A2B3C4D", customer_key: null, lines: [{ sku: "S-1", quantity: 2 }], note: "", valid_days: 14 });
  for (const bad of [{ lead_key: "" }, { lines: [] }, { lines: [null] }, { lines: [{ sku: "S-1", quantity: 0 }] }, { lines: [{ sku: "S-1", quantity: 1.5 }] },
    { lines: Array(21).fill(good.lines[0]) }, { valid_days: 91 }, { note: "x".repeat(301) }, { customer_key: 5 }]) {
    assert.equal(parseQuote({ ...good, ...bad }), null, JSON.stringify(bad));
  }
});

test("a discount is a whole number of taka", () => {
  assert.deepEqual(parseDiscount({ discount_bdt: 0 }), { discount_bdt: 0 });
  for (const bad of [-1, 1.5, "5", null, Infinity]) assert.equal(parseDiscount({ discount_bdt: bad }), null);
});

test("money shows paisa only when there is some, and order lines reveal the discount", () => {
  assert.equal(money(170100), "৳1,701");
  assert.equal(money(170150), "৳1,701.50");
  assert.equal(orderDiscount([{ line_total_bdt: 1000 }, { line_total_bdt: 700 }], 1600), 100);
  assert.equal(orderDiscount([{ line_total_bdt: 1000 }], 1000), 0);
  assert.equal(orderDiscount([], 1000), 0);
});

test("quotation keys", () => {
  assert.ok(QUOTE_KEY_PATTERN.test("Q-2026-0001"));
  for (const bad of ["Q-26-1", "Q-2026-0001/..", "q-2026-0001"]) assert.ok(!QUOTE_KEY_PATTERN.test(bad));
});

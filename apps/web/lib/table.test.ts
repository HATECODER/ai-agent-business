import assert from "node:assert/strict";
import test from "node:test";

import { ariaSort, isDirty, mobileError, nextSort, sortRows } from "./table.ts";

test("sorting is stable, numeric-aware and flips on the same column", () => {
  const rows = [{ sku: "SKU-10", qty: 2 }, { sku: "SKU-2", qty: 9 }, { sku: "sku-3", qty: 2 }];
  assert.deepEqual(sortRows(rows, r => r.sku, "asc").map(r => r.sku), ["SKU-2", "sku-3", "SKU-10"]);
  assert.deepEqual(sortRows(rows, r => r.qty, "asc").map(r => r.sku), ["SKU-10", "sku-3", "SKU-2"]);
  assert.deepEqual(sortRows(rows, r => r.qty, "desc").map(r => r.sku), ["SKU-2", "SKU-10", "sku-3"]);
  assert.deepEqual(nextSort(null, "qty", true), { key: "qty", dir: "desc" });
  assert.deepEqual(nextSort({ key: "qty", dir: "desc" }, "qty"), { key: "qty", dir: "asc" });
  assert.deepEqual(nextSort({ key: "qty", dir: "desc" }, "sku"), { key: "sku", dir: "asc" });
  assert.equal(ariaSort({ key: "sku", dir: "asc" }, "sku"), "ascending");
  assert.equal(ariaSort({ key: "sku", dir: "asc" }, "qty"), "none");
});

test("mobile numbers follow the same rule as the server; blank is allowed", () => {
  assert.equal(mobileError(""), "");
  assert.equal(mobileError(null), "");
  assert.equal(mobileError("+880 1712-345678"), "");
  assert.match(mobileError("0171234"), /11-digit/);
  assert.match(mobileError("01212345678"), /11-digit/);
});

test("dirty check compares saved and current form values", () => {
  assert.equal(isDirty({ a: 1, b: ["x"] }, { a: 1, b: ["x"] }), false);
  assert.equal(isDirty({ a: 1, b: ["x", "y"] }, { a: 1, b: ["x"] }), true);
});

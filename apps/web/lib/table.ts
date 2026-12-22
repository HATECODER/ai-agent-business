/** Sorting and form-state helpers shared by tables and forms. Pure, so they are unit-tested. */
import { BD_MOBILE_PATTERN } from "./pay.ts";

export type SortDir = "asc" | "desc";
export interface SortState<K extends string> { key: K; dir: SortDir; }

/** Clicking the sorted column flips it; a new column starts ascending (numbers: descending first). */
export function nextSort<K extends string>(current: SortState<K> | null, key: K, numeric = false): SortState<K> {
  if (current?.key === key) return { key, dir: current.dir === "asc" ? "desc" : "asc" };
  return { key, dir: numeric ? "desc" : "asc" };
}

/** Stable sort by an accessor; strings compare with numeric awareness ("SKU-2" before "SKU-10"). */
export function sortRows<T>(rows: T[], read: (row: T) => string | number, dir: SortDir): T[] {
  const collator = new Intl.Collator("en", { numeric: true, sensitivity: "base" });
  const sign = dir === "asc" ? 1 : -1;
  return rows.map((row, index) => ({ row, index })).sort((a, b) => {
    const x = read(a.row); const y = read(b.row);
    const order = typeof x === "number" && typeof y === "number" ? x - y : collator.compare(String(x), String(y));
    return order * sign || a.index - b.index;
  }).map(item => item.row);
}

/** aria-sort value for a header. */
export function ariaSort<K extends string>(state: SortState<K> | null, key: K): "ascending" | "descending" | "none" {
  return state?.key === key ? (state.dir === "asc" ? "ascending" : "descending") : "none";
}

/** Inline message for an optional Bangladeshi mobile number field, or "" when it is fine. */
export function mobileError(value: string | null): string {
  const digits = (value ?? "").replace(/[\s-]/g, "").replace(/^\+88/, "");
  if (!digits) return "";
  return BD_MOBILE_PATTERN.test(digits) ? "" : "Use an 11-digit mobile number, like 01712345678.";
}

/** True when a form differs from what was last saved. */
export function isDirty(current: unknown, saved: unknown): boolean {
  return JSON.stringify(current) !== JSON.stringify(saved);
}

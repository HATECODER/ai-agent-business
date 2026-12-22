"use client";

import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";

import { ariaSort, type SortState } from "@/lib/table";

/** A table header that sorts its column. The button keeps the plain column name as its label. */
export function SortHeader<K extends string>({ label, column, sort, onSort, numeric }: {
  label: string; column: K; sort: SortState<K> | null; onSort: (column: K) => void; numeric?: boolean;
}) {
  const state = ariaSort(sort, column);
  const Icon = state === "ascending" ? ArrowUp : state === "descending" ? ArrowDown : ArrowUpDown;
  return <th aria-sort={state} className={numeric ? "number" : undefined}>
    <button type="button" className={`sort-button${state !== "none" ? " sorted" : ""}`} onClick={() => onSort(column)}>
      {label}<Icon size={13} aria-hidden="true" />
    </button>
  </th>;
}

"use client";

import { useMemo, useState } from "react";
import { SearchX } from "lucide-react";

import type { InvoiceRow } from "@/lib/agent-types";
import { nextSort, sortRows, type SortState } from "@/lib/table";
import { EmptyState } from "./ui/EmptyState";
import { SortHeader } from "./ui/SortHeader";

type Key = "invoice" | "date" | "customer" | "total" | "paid" | "due";
const READ: Record<Key, (row: InvoiceRow) => string | number> = {
  invoice: row => row.invoice_number, date: row => row.order_date, customer: row => row.customer_key,
  total: row => row.total_bdt, paid: row => row.received_bdt, due: row => row.outstanding_bdt,
};
const NUMERIC = new Set<Key>(["total", "paid", "due"]);
const taka = (value: number) => `BDT ${value.toLocaleString("en-US")}`;

/** The invoice list with search, an unpaid-only filter and sortable columns. */
export function InvoiceTable({ rows }: { rows: InvoiceRow[] }) {
  const [query, setQuery] = useState("");
  const [unpaidOnly, setUnpaidOnly] = useState(false);
  const [sort, setSort] = useState<SortState<Key> | null>(null);
  const visible = useMemo(() => {
    const words = query.trim().toLowerCase();
    const filtered = rows.filter(row => (!unpaidOnly || row.outstanding_bdt > 0)
      && (!words || `${row.invoice_number} ${row.customer_key} ${row.order_date}`.toLowerCase().includes(words)));
    return sort ? sortRows(filtered, READ[sort.key], sort.dir) : filtered;
  }, [rows, query, unpaidOnly, sort]);
  const sortBy = (key: Key) => setSort(current => nextSort(current, key, NUMERIC.has(key)));
  const header = (label: string, key: Key) => <SortHeader label={label} column={key} sort={sort} onSort={sortBy} numeric={NUMERIC.has(key)} />;

  return <section className="panel purchase-section">
    <div className="panel-heading">
      <div><h2>All invoices</h2><p>{visible.length} of {rows.length} shown</p></div>
      <div className="filters">
        <label className="search-field"><span className="sr-only">Search invoices</span><input type="search" placeholder="Search invoices" value={query} onChange={event => setQuery(event.target.value)} /></label>
        <label className="check-filter"><input type="checkbox" checked={unpaidOnly} onChange={event => setUnpaidOnly(event.target.checked)} />Unpaid only</label>
      </div>
    </div>
    <div className="table-scroll"><table className="supplier-table">
      <thead><tr>{header("Invoice", "invoice")}{header("Date", "date")}{header("Customer", "customer")}{header("Total", "total")}{header("Paid", "paid")}{header("Due", "due")}</tr></thead>
      <tbody>{visible.map(row => <tr key={row.order_key} className={row.outstanding_bdt ? "low" : ""}>
        <td><a href={`/invoices/${encodeURIComponent(row.order_key)}`}>{row.invoice_number}</a></td>
        <td>{row.order_date}</td><td>{row.customer_key}</td><td className="number">{taka(row.total_bdt)}</td>
        <td className="number">{taka(row.received_bdt)}</td><td className="number">{row.outstanding_bdt ? <span className="status low_stock">{taka(row.outstanding_bdt)}</span> : <span className="status in_stock">Paid</span>}</td>
      </tr>)}</tbody>
    </table></div>
    {visible.length === 0 && <EmptyState icon={SearchX} title={rows.length ? "No matching invoices" : "No invoices yet"}>{rows.length ? "Try another search or clear the filter." : "Invoices appear here for every confirmed or delivered order."}</EmptyState>}
  </section>;
}

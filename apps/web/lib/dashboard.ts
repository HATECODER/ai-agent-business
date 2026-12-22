/**
 * Pure helpers for the "Today" dashboard. Every figure is a count or sum of rows the API returned;
 * nothing here invents or estimates business numbers.
 */
import type { AgentProposal, AppointmentRow, AppointmentsView, Draft, InvoiceList, InvoiceRow, WorkflowList } from "./agent-types.ts";
import { inventoryStatus, type InventoryItem } from "./inventory.ts";

/** One dashboard card's data: loaded, hidden by the user's role, or temporarily unavailable. */
export type Section<T> = { status: "ready"; data: T } | { status: "denied" } | { status: "unavailable" };

export interface StockHealth {
  total: number;
  inStock: number;
  low: number;
  out: number;
  /** Items needing attention, out-of-stock first, then lowest quantity relative to its threshold. */
  attention: InventoryItem[];
}

export function stockHealth(items: InventoryItem[], limit = 5): StockHealth {
  let low = 0; let out = 0;
  const attention: InventoryItem[] = [];
  for (const item of items) {
    const status = inventoryStatus(item);
    if (status === "low_stock") { low += 1; attention.push(item); }
    if (status === "out_of_stock") { out += 1; attention.push(item); }
  }
  attention.sort((a, b) => a.quantity - b.quantity || a.quantity / Math.max(a.low_stock_threshold, 1) - b.quantity / Math.max(b.low_stock_threshold, 1));
  return { total: items.length, inStock: items.length - low - out, low, out, attention: attention.slice(0, limit) };
}

export interface Collections {
  referenceDate: string;
  invoiced: number;
  received: number;
  outstanding: number;
  unpaidCount: number;
  /** Largest amounts still owed first. */
  unpaid: InvoiceRow[];
}

export function collections(list: InvoiceList, limit = 5): Collections {
  const unpaid = list.invoices.filter(row => row.outstanding_bdt > 0).sort((a, b) => b.outstanding_bdt - a.outstanding_bdt);
  return {
    referenceDate: list.reference_date,
    invoiced: list.invoices.reduce((sum, row) => sum + row.total_bdt, 0),
    received: list.invoices.reduce((sum, row) => sum + row.received_bdt, 0),
    outstanding: unpaid.reduce((sum, row) => sum + row.outstanding_bdt, 0),
    unpaidCount: unpaid.length,
    unpaid: unpaid.slice(0, limit),
  };
}

export interface DayPlan { date: string; booked: AppointmentRow[]; upcoming: number; }

/** Booked appointments on the view's reference date, in time order, plus how many more are booked later. */
export function dayPlan(view: AppointmentsView): DayPlan {
  const booked = view.appointments.filter(row => row.status === "booked");
  const today = booked.filter(row => row.date === view.reference_date).sort((a, b) => a.time.localeCompare(b.time));
  return { date: view.reference_date, booked: today, upcoming: booked.length - today.length };
}

/** Oldest pending proposals first, so nothing waits forever. */
export function pendingFirst(proposals: AgentProposal[], limit = 3): AgentProposal[] {
  return proposals.filter(p => p.status === "pending").sort((a, b) => a.created_at.localeCompare(b.created_at)).slice(0, limit);
}

export function recentDrafts(drafts: Draft[], limit = 3): Draft[] {
  return drafts.filter(d => d.status === "draft").sort((a, b) => b.created_at.localeCompare(a.created_at)).slice(0, limit);
}

export function workflowsOn(list: WorkflowList): number {
  return list.rules.filter(rule => rule.enabled).length;
}

/** "Good morning" in English and Bangla for an hour of the day in Dhaka (0–23). */
export function greeting(hour: number): { en: string; bn: string } {
  if (hour >= 5 && hour < 12) return { en: "Good morning", bn: "শুভ সকাল" };
  if (hour >= 12 && hour < 17) return { en: "Good afternoon", bn: "শুভ দুপুর" };
  if (hour >= 17 && hour < 21) return { en: "Good evening", bn: "শুভ সন্ধ্যা" };
  return { en: "Hello", bn: "স্বাগতম" };
}

/** Share of a total as a whole percentage, safe for zero totals. */
export function percent(part: number, total: number): number {
  return total > 0 ? Math.round((part / total) * 100) : 0;
}

export const taka = (value: number): string => `৳${value.toLocaleString("en-US")}`;

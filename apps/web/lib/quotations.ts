/** Quotation types and request checks. Prices and totals come from the API; nothing here sets one. */
import { taka } from "./dashboard.ts";

export type QuoteStatus = "approved" | "sent" | "accepted" | "expired" | "converted" | "cancelled";

export const QUOTE_STATUS_NAMES: Record<QuoteStatus, string> = {
  approved: "Approved", sent: "Shared", accepted: "Accepted", expired: "Expired", converted: "Ordered", cancelled: "Cancelled",
};
/** Existing pill colours: waiting, good, bad. */
export const QUOTE_STATUS_TONE: Record<QuoteStatus, string> = {
  approved: "pending", sent: "pending", accepted: "live", expired: "expired", converted: "live", cancelled: "expired",
};

export interface QuotationRow {
  quote_key: string; status: QuoteStatus; customer_name: string; lead_key: string | null; customer_key: string | null;
  valid_until: string; total_bdt: number; created_at: string;
}
export interface QuotationLine { sku?: string; product: string; quantity: number; unit_price_minor: number; line_total_minor: number; }
export interface Quotation extends QuotationRow {
  phone_last4: string | null; subtotal_minor: number; discount_minor: number; total_minor: number; note: string;
  sent_at: string | null; accepted_at: string | null; order_key: string | null; lines: QuotationLine[];
}
export interface QuotationList { quotations: QuotationRow[]; }
export interface CatalogItem { sku: string; product: string; price_minor: number; in_stock: number; }
export interface ShareResponse { url: string | null; expires_at: string | null; message: string; whatsapp_url: string; }
export interface PublicQuotation {
  shop_name: string; contact_info: string; delivery_info: string; quote_key: string; status: QuoteStatus; valid_until: string;
  note: string; subtotal_minor: number; discount_minor: number; total_minor: number; lines: QuotationLine[];
}

export const QUOTE_KEY_PATTERN = /^Q-\d{4}-\d{4,6}$/;
export const QUOTE_ACTIONS = ["share", "cancel", "convert"] as const;
export const MAX_QUOTE_LINES = 20;
export const DEFAULT_VALID_DAYS = 14;

/** Money kept in paisa, shown in taka with paisa only when there is some. */
export function money(minor: number): string {
  return minor % 100 === 0 ? taka(minor / 100) : `৳${(minor / 100).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

/** What an order's lines add up to beyond its total, which is the discount given; 0 when they match. */
export function orderDiscount(lines: { line_total_bdt: number }[], total: number): number {
  return Math.max(0, lines.reduce((sum, line) => sum + line.line_total_bdt, 0) - total);
}

const key = (value: unknown, limit: number): string | null | undefined => {
  if (value === null || value === undefined || value === "") return null;
  return typeof value === "string" && value.trim().length <= limit ? value.trim() || null : undefined;
};
const whole = (value: unknown, min: number, max: number): value is number => typeof value === "number" && Number.isInteger(value) && value >= min && value <= max;

export interface QuoteBody {
  lead_key: string | null; customer_key: string | null; lines: { sku: string; quantity: number }[]; note: string; valid_days: number;
}

/** Shape and size only. A price or discount in the request is dropped here and refused by the API. */
export function parseQuote(body: Record<string, unknown>): QuoteBody | null {
  const lead = key(body.lead_key, 40); const customer = key(body.customer_key, 120);
  const note = body.note ?? ""; const days = body.valid_days ?? DEFAULT_VALID_DAYS;
  if (lead === undefined || customer === undefined || (!lead && !customer)) return null;
  if (typeof note !== "string" || note.length > 300 || !whole(days, 1, 90)) return null;
  if (!Array.isArray(body.lines) || body.lines.length < 1 || body.lines.length > MAX_QUOTE_LINES) return null;
  const lines = [];
  for (const line of body.lines as { sku?: unknown; quantity?: unknown }[]) {
    if (typeof line?.sku !== "string" || !line.sku || line.sku.length > 120 || !whole(line.quantity, 1, 10_000)) return null;
    lines.push({ sku: line.sku, quantity: line.quantity });
  }
  return { lead_key: lead, customer_key: customer, lines, note: note.trim(), valid_days: days };
}

export function parseDiscount(body: Record<string, unknown>): { discount_bdt: number } | null {
  return whole(body.discount_bdt, 0, 100_000_000) ? { discount_bdt: body.discount_bdt } : null;
}

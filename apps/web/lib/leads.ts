/** Lead types, labels and request checks. Scores and reasons come from the API; nothing is computed here. */

export const LEAD_STATUSES = ["new", "contacted", "qualified", "quoted", "won", "lost"] as const;
export const LEAD_SOURCES = ["walk_in", "phone", "facebook", "whatsapp", "widget", "import"] as const;
export const CONTACT_KINDS = ["call", "message", "note"] as const;
export type LeadStatus = (typeof LEAD_STATUSES)[number];
export type LeadSource = (typeof LEAD_SOURCES)[number];
export type ContactKind = (typeof CONTACT_KINDS)[number];
export type Band = "hot" | "warm" | "cold";

export const STATUS_NAMES: Record<LeadStatus, string> = {
  new: "New", contacted: "Contacted", qualified: "Qualified", quoted: "Quoted", won: "Won", lost: "Lost",
};
export const SOURCE_NAMES: Record<LeadSource, string> = {
  walk_in: "Walk-in", phone: "Phone", facebook: "Facebook", whatsapp: "WhatsApp", widget: "Website chat", import: "CSV import",
};
export const BAND_NAMES: Record<Band, string> = { hot: "Hot", warm: "Warm", cold: "Cold" };
export const CONTACT_NAMES: Record<ContactKind, string> = { call: "Phone call", message: "Message", note: "Note only" };

export interface ScoreReason { rule: string; label: string; points: number; applied: boolean; }

export interface Lead {
  lead_key: string; name: string; phone: string | null; phone_last4: string | null; source: LeadSource; status: LeadStatus;
  interest: string; expected_value_bdt: number | null; customer_key: string | null; assigned_to: string | null;
  assigned_to_you: boolean; next_follow_up_on: string | null; lost_reason: string | null; record_version: number;
  created_at: string; last_contact_on: string | null; score: number; band: Band; reasons: ScoreReason[];
}

export interface LeadList { leads: Lead[]; status_counts: Record<string, number>; truncated: boolean; }
export interface TimelineEvent { at: string; kind: string; channel: string; summary: string; }
export interface TimelinePage { events: TimelineEvent[]; next_cursor: string | null; }
export interface LeadDetail { lead: Lead; timeline: TimelinePage; }
export interface CustomerHistory { customer_key: string; name: string; timeline: TimelinePage; }

export const LEAD_KEY_PATTERN = /^LD-[0-9A-Z]{4,20}$/;
const CURSOR = /^[0-9T:.+Z-]{10,40}~[\w:.-]{1,150}$/;

/** The page cursor from the address bar, or null when it is missing or not one of ours. */
export function timelineCursor(value: string | string[] | undefined): string | null {
  return typeof value === "string" && CURSOR.test(value) ? value : null;
}

const oneOf = <T extends string>(list: readonly T[], value: unknown): value is T => list.includes(value as T);
const text = (value: unknown, limit: number): string | null => {
  const clean = typeof value === "string" ? value.trim() : value === undefined || value === null ? "" : null;
  return clean !== null && clean.length <= limit ? clean : null;
};

export interface LeadBody {
  name: string; phone: string | null; source: LeadSource; interest: string; expected_value_bdt: number | null; customer_key: string | null;
}

/** Shape and size only; the API validates phone numbers and customer codes and explains any problem. */
export function parseLead(body: Record<string, unknown>): LeadBody | null {
  const name = text(body.name, 120); const phone = text(body.phone, 30);
  const interest = text(body.interest, 200); const customer = text(body.customer_key, 120);
  const value = body.expected_value_bdt ?? null;
  if (!name || name.length < 2 || phone === null || interest === null || customer === null) return null;
  if (!oneOf(LEAD_SOURCES, body.source)) return null;
  if (value !== null && (typeof value !== "number" || !Number.isInteger(value) || value < 0 || value > 100_000_000)) return null;
  return { name, phone: phone || null, source: body.source, interest, expected_value_bdt: value, customer_key: customer || null };
}

export interface LeadChange {
  record_version: number; status: LeadStatus | null; next_follow_up_on: string | null; assign_to_me: boolean; lost_reason: string;
}

export function parseLeadChange(body: Record<string, unknown>): LeadChange | null {
  const version = body.record_version; const status = body.status ?? null; const date = body.next_follow_up_on ?? null;
  const reason = text(body.lost_reason, 200);
  if (typeof version !== "number" || !Number.isInteger(version) || version < 1 || reason === null) return null;
  if (status !== null && !oneOf(LEAD_STATUSES, status)) return null;
  if (date !== null && (typeof date !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(date))) return null;
  if (status === null && date === null && body.assign_to_me !== true) return null;
  return { record_version: version, status, next_follow_up_on: date, assign_to_me: body.assign_to_me === true, lost_reason: reason };
}

export function parseContact(body: Record<string, unknown>): { kind: ContactKind; note: string } | null {
  const note = text(body.note, 300);
  return note && note.length >= 2 && oneOf(CONTACT_KINDS, body.kind) ? { kind: body.kind, note } : null;
}

/** Pipeline columns in order; each keeps the API's highest-score-first order. */
export function pipeline(leads: Lead[]): { status: LeadStatus; leads: Lead[] }[] {
  return LEAD_STATUSES.map(status => ({ status, leads: leads.filter(lead => lead.status === status) }));
}

const EVENT_NAMES: Record<string, string> = {
  order_pending: "Order placed", order_confirmed: "Order confirmed", order_delivered: "Order delivered", order_cancelled: "Order cancelled",
  payment: "Payment", lead_created: "Lead added", lead_updated: "Lead updated", lead_note: "Note", lead_call: "Phone call", lead_message: "Message",
  quote_approved: "Quotation approved", quote_sent: "Quotation shared", quote_accepted: "Quotation accepted", quote_converted: "Quotation ordered", quote_cancelled: "Quotation cancelled", handoff: "Asked for a person", follow_up_drafted: "Follow-up drafted",
};

/** Plain words for a timeline row; a kind this page does not know yet shows as its own name. */
export function eventName(kind: string): string {
  const words = kind.replace(/_/gu, " ");
  return EVENT_NAMES[kind] ?? words.charAt(0).toUpperCase() + words.slice(1);
}

export const phoneText = (lead: Pick<Lead, "phone" | "phone_last4">): string =>
  lead.phone ?? (lead.phone_last4 ? `••• ${lead.phone_last4}` : "No phone");

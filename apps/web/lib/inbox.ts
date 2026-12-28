/** Inbox types and labels: website chats that a person must answer. */

import type { Lead, TimelinePage } from "./leads.ts";

export type TicketReason = "discount" | "complaint" | "custom_order" | "human_requested" | "policy_refusal";
export type TicketStatus = "open" | "assigned" | "resolved";

export interface Ticket {
  ticket_key: string; reason: TicketReason; status: TicketStatus; opened_at: string; first_reply_at: string | null; resolved_at: string | null;
  assigned_to: string | null; assigned_to_you: boolean; lead_key: string | null; customer_name: string | null;
  waiting_minutes: number; needs_reply: boolean; chat_ended: boolean;
  /** Linked to an existing lead only by a phone the visitor typed: it may not be them. */
  phone_unverified?: boolean;
  /** Started by a signed-in customer from the customer area. */
  verified_customer?: boolean;
}
export interface InboxView { tickets: Ticket[]; open_count: number; median_first_reply_minutes: number | null; }
export interface TicketMessage { position: number; role: "customer" | "agent" | "owner"; body: string; created_at: string; }
export interface TicketDetail { ticket: Ticket; messages: TicketMessage[]; lead: Lead | null; timeline: TimelinePage; }

export const TICKET_KEY_PATTERN = /^HT-[0-9A-F]{8}$/;
export const TICKET_ACTIONS = ["reply", "assign", "resolve"] as const;
export const REASON_NAMES: Record<TicketReason, string> = {
  discount: "Asked for a discount", complaint: "Has a complaint", custom_order: "Wants a custom order",
  human_requested: "Asked for a person", policy_refusal: "Asked about a payment",
};

export function minutesText(minutes: number): string {
  if (minutes < 1) return "under a minute";
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  return hours < 48 ? `${hours} h${minutes % 60 && hours < 10 ? ` ${minutes % 60} min` : ""}` : `${Math.floor(hours / 24)} days`;
}

export function ticketState(ticket: Pick<Ticket, "status" | "needs_reply" | "waiting_minutes">): string {
  if (ticket.status === "resolved") return "Resolved";
  return ticket.needs_reply ? `Waiting ${minutesText(ticket.waiting_minutes)}` : "Replied";
}

/** The call for one ticket action, or null when the request is not one of ours. */
export function ticketCall(key: string, action: string, body: Record<string, unknown>): { path: string; body: unknown } | null {
  if (!TICKET_KEY_PATTERN.test(key) || !(TICKET_ACTIONS as readonly string[]).includes(action)) return null;
  if (action !== "reply") return { path: `/api/v1/inbox/${key}/${action}`, body: undefined };
  const message = typeof body.message === "string" ? body.message.trim() : "";
  return message && message.length <= 1000 ? { path: `/api/v1/inbox/${key}/reply`, body: { message } } : null;
}

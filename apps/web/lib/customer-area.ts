/**
 * The customer area (/my): types from the API, request checks and labels. Pure, so it is
 * unit-tested. A customer is a login with grants in shops, never a member of a workspace.
 */

export const SHOP_ID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
export const LINK_TOKEN_PATTERN = /^[A-Za-z0-9_-]{22}$/;
export const LINK_KINDS = ["quote", "pay", "invite"] as const;
export type LinkKind = (typeof LINK_KINDS)[number];

/** Where a customer signs up or signs in; they land in their own area, never on "Create your business". */
export const CUSTOMER_SIGN_UP = "/auth/login?screen_hint=signup&returnTo=/my";
export const CUSTOMER_SIGN_IN = "/auth/login?returnTo=/my";

export interface CustomerShop { shop_id: string; shop_name: string; linked_at: string }
export interface CustomerQuote {
  quote_key: string; status: string; valid_until: string; total_minor: number; created_at: string;
  /** The shop has a live link for it, so it can be opened (and accepted) here. */
  can_open?: boolean;
}
export interface CustomerOrder {
  order_key: string; order_date: string; status: string;
  total_minor: number; received_minor: number; outstanding_minor: number;
  /** The shop has a live pay link for it, so the bill can be opened (and paid) here. */
  can_open?: boolean;
}
export interface CustomerShopView {
  shop_name: string; contact_info: string;
  /** False when this login saved single documents only, not the customer's whole history. */
  full_history: boolean;
  quotations: CustomerQuote[]; orders: CustomerOrder[];
}
export interface CustomerChatMessage { role: "customer" | "agent" | "owner"; body: string; created_at: string }
/** The customer's earlier chats with one shop, and whether the shop's chat is on. */
export interface CustomerChats { available: boolean; messages: CustomerChatMessage[] }
export const CHAT_ACTIONS = ["start", "message", "messages"] as const;

export interface LinkResponse { shop_id: string; shop_name: string; added: boolean; message: string }

export function isShopId(value: string): boolean {
  return SHOP_ID_PATTERN.test(value);
}

/** The body the browser may send to save a link to the account, or null. */
export function parseLinkBody(body: Record<string, unknown>): { kind: LinkKind; token: string } | null {
  const { kind, token } = body;
  if (typeof kind !== "string" || !(LINK_KINDS as readonly string[]).includes(kind)) return null;
  if (typeof token !== "string" || !LINK_TOKEN_PATTERN.test(token)) return null;
  return { kind: kind as LinkKind, token };
}

/** Amounts arrive in paisa; show taka, with paisa only when there are some. */
export function takaFromMinor(minor: number): string {
  const whole = Math.trunc(minor / 100);
  const paisa = Math.abs(minor % 100);
  return `৳${whole.toLocaleString("en-US")}${paisa ? `.${String(paisa).padStart(2, "0")}` : ""}`;
}

const QUOTE_LABELS: Record<string, string> = {
  approved: "Ready", sent: "Sent to you", accepted: "Accepted", converted: "Ordered", cancelled: "Cancelled",
};
const ORDER_LABELS: Record<string, string> = {
  pending: "Pending", confirmed: "Confirmed", delivered: "Delivered", cancelled: "Cancelled",
};

/** A quotation's state for the customer; past its date and not yet accepted reads "Expired". */
export function quoteLabel(quote: Pick<CustomerQuote, "status" | "valid_until">, today: string): string {
  if ((quote.status === "approved" || quote.status === "sent") && quote.valid_until < today) return "Expired";
  return QUOTE_LABELS[quote.status] ?? quote.status;
}

export function orderLabel(order: Pick<CustomerOrder, "status" | "outstanding_minor">): string {
  const base = ORDER_LABELS[order.status] ?? order.status;
  if (order.status === "cancelled") return base;
  return order.outstanding_minor > 0 ? `${base} · ${takaFromMinor(order.outstanding_minor)} due` : `${base} · Paid`;
}

// --- The shop's side: who can open a customer or lead in the portal -------------------

/** A shop's own key for a customer, lead, quotation or order. */
export const DOC_KEY_PATTERN = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$/;
const PORTAL_KEY = DOC_KEY_PATTERN;
const PORTAL_EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
export type PortalTarget = { customer_key: string } | { lead_key: string };

export interface PortalLink { id: string; linked_via: string; scope: "history" | "quotation" | "order"; document_key: string | null; created_at: string }
export interface PortalInvite { id: string; email: string | null; created_at: string; expires_at: string }
export interface PortalAccess { links: PortalLink[]; invitations: PortalInvite[] }
export interface CreatedPortalInvite { id: string; invite_url: string; expires_at: string }

/** Exactly one of customer_key or lead_key, as the API expects; null otherwise. */
export function parsePortalTarget(value: { customer_key?: unknown; lead_key?: unknown }): PortalTarget | null {
  const customer = typeof value.customer_key === "string" && value.customer_key ? value.customer_key : null;
  const lead = typeof value.lead_key === "string" && value.lead_key ? value.lead_key : null;
  if ((customer === null) === (lead === null)) return null;
  const key = (customer ?? lead) as string;
  if (!PORTAL_KEY.test(key)) return null;
  return customer ? { customer_key: key } : { lead_key: key };
}

/** The body for a new portal invitation: the target plus an optional email; null when invalid. */
export function parsePortalInvite(body: Record<string, unknown>): (PortalTarget & { email?: string }) | null {
  const target = parsePortalTarget(body);
  if (!target) return null;
  if (body.email === undefined || body.email === null || body.email === "") return target;
  if (typeof body.email !== "string") return null;
  const email = body.email.trim().toLowerCase();
  if (email.length > 254 || !PORTAL_EMAIL.test(email)) return null;
  return { ...target, email };
}

export function portalQuery(target: PortalTarget): string {
  return "customer_key" in target ? `customer_key=${encodeURIComponent(target.customer_key)}` : `lead_key=${encodeURIComponent(target.lead_key)}`;
}

/** What one live grant lets the customer see, in the shop's words. */
export function portalLinkLabel(link: Pick<PortalLink, "scope" | "document_key" | "linked_via">): string {
  if (link.scope === "quotation") return link.document_key ? `Quotation ${link.document_key} only` : "One quotation only";
  if (link.scope === "order") return link.document_key ? `Invoice ${link.document_key} only` : "One invoice only";
  return link.linked_via === "chat" ? "Their chats and quotations" : "Full history with your shop";
}

export function portalInviteMessage(url: string): string {
  return `See your quotations, orders and bills from our shop in one place. Sign in or create a free account with this link (it works once, for 7 days): ${url}`;
}

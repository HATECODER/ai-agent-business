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
export interface CustomerQuote { quote_key: string; status: string; valid_until: string; total_minor: number; created_at: string }
export interface CustomerOrder {
  order_key: string; order_date: string; status: string;
  total_minor: number; received_minor: number; outstanding_minor: number;
}
export interface CustomerShopView {
  shop_name: string; contact_info: string;
  /** False when this login saved single documents only, not the customer's whole history. */
  full_history: boolean;
  quotations: CustomerQuote[]; orders: CustomerOrder[];
}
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

/** Invoice pay page types and input checks (mirror backend/app/pay_links.py). */

export const PAY_TOKEN_PATTERN = /^[A-Za-z0-9_-]{22}$/;
export const TRX_ID_PATTERN = /^[A-Za-z0-9]{8,12}$/;
export const LAST3_PATTERN = /^[0-9]{3}$/;
export const BD_MOBILE_PATTERN = /^01[3-9][0-9]{8}$/;

export type PayMethod = "bkash" | "nagad" | "cod";

export interface PublicInvoice {
  shop_name: string;
  contact_info: string;
  invoice_number: string;
  order_date: string;
  total_bdt: number;
  received_bdt: number;
  outstanding_bdt: number;
  expires_at: string;
  lines: { product: string; quantity: number; line_total_bdt: number }[];
  bkash_number: string | null;
  bkash_type: "payment" | "send_money" | null;
  nagad_number: string | null;
  cod_enabled: boolean;
  pay_note: string;
  pending_claim: boolean;
}

export interface ClaimBody { method: PayMethod; trx_id: string; sender_last3: string }
export interface ClaimResult { status: string; message: string }

export interface PayLinkResponse {
  order_key: string;
  url: string;
  expires_at: string;
  outstanding_bdt: number;
  message: string;
  whatsapp_url: string;
}

export interface PaymentSettings {
  bkash_number: string | null;
  bkash_type: "payment" | "send_money";
  nagad_number: string | null;
  cod_enabled: boolean;
  pay_note: string;
  updated_at?: string | null;
}

export interface PaymentClaim {
  id: string;
  order_key: string;
  customer_key: string;
  method: PayMethod;
  amount_bdt: number;
  outstanding_bdt: number;
  trx_id: string | null;
  sender_last3: string | null;
  created_at: string;
}

/** A customer's payment report, or null when it is malformed. */
export function parseClaimBody(value: unknown): ClaimBody | null {
  if (!value || typeof value !== "object") return null;
  const raw = value as Record<string, unknown>;
  const method = raw.method;
  if (method !== "bkash" && method !== "nagad" && method !== "cod") return null;
  if (method === "cod") return { method, trx_id: "", sender_last3: "" };
  const trx = typeof raw.trx_id === "string" ? raw.trx_id.trim().toUpperCase() : "";
  const last3 = typeof raw.sender_last3 === "string" ? raw.sender_last3.trim() : "";
  if (!TRX_ID_PATTERN.test(trx) || !LAST3_PATTERN.test(last3)) return null;
  return { method, trx_id: trx, sender_last3: last3 };
}

/** Payment settings from the form, or an error message. Numbers lose spaces, dashes and +88. */
export function parsePaymentSettings(value: unknown): PaymentSettings | string {
  if (!value || typeof value !== "object") return "Enter the payment details.";
  const raw = value as Record<string, unknown>;
  const number = (field: unknown): string | null | undefined => {
    if (field === null || field === undefined || field === "") return null;
    if (typeof field !== "string") return undefined;
    const digits = field.replace(/[\s-]/g, "").replace(/^\+88/, "");
    if (!digits) return null;
    return BD_MOBILE_PATTERN.test(digits) ? digits : undefined;
  };
  const bkash = number(raw.bkash_number);
  const nagad = number(raw.nagad_number);
  if (bkash === undefined || nagad === undefined) return "Use an 11-digit Bangladeshi mobile number, like 01712345678.";
  const note = typeof raw.pay_note === "string" ? raw.pay_note.replace(/\s+/g, " ").trim() : "";
  if (note.length > 200) return "Keep the note under 200 characters.";
  return {
    bkash_number: bkash,
    bkash_type: raw.bkash_type === "send_money" ? "send_money" : "payment",
    nagad_number: nagad,
    cod_enabled: raw.cod_enabled === true,
    pay_note: note,
  };
}

/** wa.me opens WhatsApp with the text filled in; the owner chooses the chat and taps send. */
export function whatsappUrl(message: string): string {
  return `https://wa.me/?text=${encodeURIComponent(message)}`;
}

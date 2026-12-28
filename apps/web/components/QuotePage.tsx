"use client";

import { useState, type ReactNode } from "react";
import { Check } from "lucide-react";

import { money, type PublicQuotation } from "@/lib/quotations";
import { QuoteSummary } from "./QuoteLines";
import { PublicFrame } from "./ui/PublicFrame";

/** What the customer sees: the shop, the prices and an Accept button. Accepting places no order by itself. */
/** ``submitPath`` is set in the customer area: the accept goes through the signed-in customer, not a link. */
export function QuotePage({ token, quote, save = null, submitPath }: { token: string; quote: PublicQuotation; save?: ReactNode; submitPath?: string }) {
  const [status, setStatus] = useState(quote.status);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const accepted = status === "accepted" || status === "converted";

  async function accept() {
    setBusy(true); setError("");
    try {
      const response = await fetch(submitPath ?? `/api/quote/${token}`, { method: "POST", credentials: submitPath ? "same-origin" : "omit" });
      const payload = (await response.json()) as { status?: PublicQuotation["status"]; message?: string; detail?: string };
      if (response.ok && payload.status) { setStatus(payload.status); setMessage(payload.message ?? ""); }
      else setError(payload.detail ?? "Something went wrong. Try again. · আবার চেষ্টা করুন।");
    } catch { setError("Something went wrong. Try again. · আবার চেষ্টা করুন।"); } finally { setBusy(false); }
  }

  return <PublicFrame brand={false}>
    <section className="panel pay-card">
      <span className="eyebrow">{quote.shop_name}</span>
      <h1>{money(quote.total_minor)}</h1>
      <p>Quotation · কোটেশন {quote.quote_key} · valid until · মেয়াদ {quote.valid_until}</p>
      <QuoteSummary lines={quote.lines} subtotal={quote.subtotal_minor} discount={quote.discount_minor} total={quote.total_minor} />
      {quote.note && <p>{quote.note}</p>}
      {quote.delivery_info && <p>Delivery · ডেলিভারি: {quote.delivery_info}</p>}
      {quote.contact_info && <p>Contact · যোগাযোগ: {quote.contact_info}</p>}
    </section>
    <section className="panel pay-card" aria-live="polite">
      {accepted ? <><h2>Accepted · গ্রহণ করা হয়েছে</h2><p>{message || "The shop knows and will contact you. · দোকান আপনার সাথে যোগাযোগ করবে।"}</p></>
        : status === "expired" ? <><h2>Expired · মেয়াদ শেষ</h2><p>{message || "Ask the shop for a new quotation. · দোকান থেকে নতুন কোটেশন চেয়ে নিন।"}</p></>
        : <><h2>Do you accept? · আপনি কি রাজি?</h2>
          <p>The shop will contact you to confirm the order. You pay nothing now. · এখন কোনো টাকা দিতে হবে না।</p>
          <button type="button" className="primary-button" disabled={busy} onClick={accept}><Check size={16} aria-hidden="true" />{busy ? "Sending…" : "Accept · রাজি আছি"}</button></>}
      {error && <p className="proposal-error" role="alert">{error}</p>}
    </section>
    {save}
  </PublicFrame>;
}

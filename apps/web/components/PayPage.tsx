"use client";

import { ShieldCheck } from "lucide-react";
import { FormEvent, useState, type ReactNode } from "react";

import { LAST3_PATTERN, TRX_ID_PATTERN, type ClaimResult, type PayMethod, type PublicInvoice } from "@/lib/pay";
import { orderDiscount } from "@/lib/quotations";
import { PublicFrame } from "./ui/PublicFrame";

const taka = (value: number) => `BDT ${value.toLocaleString("en-US")}`;

function CopyButton({ value, label }: { value: string; label: string }) {
  const [done, setDone] = useState(false);
  async function copy() {
    try { await navigator.clipboard.writeText(value); setDone(true); setTimeout(() => setDone(false), 1500); } catch { setDone(false); }
  }
  return <button type="button" className="secondary-button" onClick={copy} aria-label={`Copy ${label}`}>{done ? "Copied" : "Copy"}</button>;
}

function Steps({ method, invoice }: { method: PayMethod; invoice: PublicInvoice }) {
  if (method === "cod") return <p>Pay {taka(invoice.outstanding_bdt)} in cash when your order arrives. · ডেলিভারির সময় নগদে পরিশোধ করুন।</p>;
  const bkash = method === "bkash";
  const number = (bkash ? invoice.bkash_number : invoice.nagad_number) ?? "";
  const action = bkash && invoice.bkash_type === "payment" ? "Make Payment" : "Send Money";
  return <div className="pay-steps">
    <div className="pay-copy-row"><span>{bkash ? "bKash" : "Nagad"} number</span><strong>{number}</strong><CopyButton value={number} label="number" /></div>
    <div className="pay-copy-row"><span>Amount</span><strong>{taka(invoice.outstanding_bdt)}</strong><CopyButton value={String(invoice.outstanding_bdt)} label="amount" /></div>
    <div className="pay-copy-row"><span>Reference</span><strong>{invoice.invoice_number}</strong><CopyButton value={invoice.invoice_number} label="reference" /></div>
    <ol>
      <li>Open the {bkash ? "bKash" : "Nagad"} app and choose <strong>{action}</strong>.</li>
      <li>Enter the number and amount above. Use {invoice.invoice_number} as the reference.</li>
      <li>After paying, enter the transaction ID (TrxID) from the SMS below.</li>
    </ol>
  </div>;
}

/** ``submitPath`` is set in the customer area: the report goes through the signed-in customer, not a link. */
export function PayPage({ token, invoice, save = null, submitPath }: { token: string; invoice: PublicInvoice; save?: ReactNode; submitPath?: string }) {
  const methods: PayMethod[] = [
    ...(invoice.bkash_number ? ["bkash" as const] : []),
    ...(invoice.nagad_number ? ["nagad" as const] : []),
    ...(invoice.cod_enabled ? ["cod" as const] : []),
  ];
  const [method, setMethod] = useState<PayMethod | null>(methods[0] ?? null);
  const [trx, setTrx] = useState("");
  const [last3, setLast3] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<ClaimResult | null>(null);
  const [error, setError] = useState("");
  const paid = invoice.outstanding_bdt <= 0;
  const discount = orderDiscount(invoice.lines, invoice.total_bdt);
  const valid = method === "cod" || (TRX_ID_PATTERN.test(trx.trim()) && LAST3_PATTERN.test(last3.trim()));

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!method || !valid) return;
    setBusy(true); setError("");
    try {
      const response = await fetch(submitPath ?? `/api/pay/${encodeURIComponent(token)}/claim`, {
        method: "POST", headers: { "Content-Type": "application/json" }, credentials: submitPath ? "same-origin" : "omit",
        body: JSON.stringify({ method, trx_id: trx.trim(), sender_last3: last3.trim() }),
      });
      const payload = (await response.json()) as ClaimResult | { detail?: string };
      if (!response.ok || !("status" in payload)) { setError("detail" in payload && payload.detail ? payload.detail : "Something went wrong. Try again."); return; }
      if (payload.status === "received") setResult(payload); else setError(payload.message);
    } catch { setError("Something went wrong. Try again."); } finally { setBusy(false); }
  }

  return <PublicFrame brand={false}>
    <section className="panel pay-card">
      <span className="eyebrow">{invoice.shop_name}</span>
      <h1>{paid ? "Paid in full · সম্পূর্ণ পরিশোধিত" : `${taka(invoice.outstanding_bdt)} due · বাকি`}</h1>
      <p>Invoice {invoice.invoice_number} · {invoice.order_date}</p>
      {invoice.lines.length > 0 && <table className="supplier-table">
        <tbody>{invoice.lines.map((line, index) => <tr key={`${index}-${line.product}`}><td>{line.product} × {line.quantity}</td><td>{taka(line.line_total_bdt)}</td></tr>)}</tbody>
        <tfoot>{discount > 0 && <tr><th>Discount · ছাড়</th><th>−{taka(discount)}</th></tr>}<tr><th>Total</th><th>{taka(invoice.total_bdt)}</th></tr>{invoice.received_bdt > 0 && <tr><th>Paid</th><th>{taka(invoice.received_bdt)}</th></tr>}</tfoot>
      </table>}
    </section>

    {!paid && !result && <section className="panel pay-card">
      <h2>How would you like to pay? · কীভাবে পরিশোধ করবেন?</h2>
      {methods.length === 0 && <p>The shop has not added payment options yet. Please contact them{invoice.contact_info ? `: ${invoice.contact_info}` : "."}</p>}
      <div className="pay-methods" role="radiogroup" aria-label="Payment method">
        {methods.map(option => <button key={option} type="button" role="radio" aria-checked={method === option}
          className={method === option ? "primary-button" : "secondary-button"} onClick={() => { setMethod(option); setError(""); }}>
          {option === "bkash" ? "bKash" : option === "nagad" ? "Nagad" : "Cash on delivery"}
        </button>)}
      </div>
      {method && <Steps method={method} invoice={invoice} />}
      {invoice.pay_note && <p className="answer-meta">{invoice.pay_note}</p>}
      {method && <form className="pay-form" onSubmit={submit}>
        {method !== "cod" && <>
          <label>Transaction ID (TrxID)<input value={trx} onChange={event => setTrx(event.target.value)} maxLength={12} autoComplete="off" inputMode="text" placeholder="e.g. 9BC4D7E2FA" /></label>
          <label>Last 3 digits of your {method === "bkash" ? "bKash" : "Nagad"} number<input value={last3} onChange={event => setLast3(event.target.value.replace(/\D/g, ""))} maxLength={3} inputMode="numeric" autoComplete="off" /></label>
        </>}
        <button className="primary-button" disabled={busy || !valid}>{busy ? "Sending…" : method === "cod" ? "I'll pay cash on delivery" : "I have paid"}</button>
      </form>}
      {invoice.pending_claim && <p className="answer-meta">A payment report for this invoice is already waiting for the shop to check.</p>}
      {error && <p className="notice error" role="alert">{error}</p>}
    </section>}

    {result && <section className="panel pay-card" role="status">
      <h2>Thank you · ধন্যবাদ</h2>
      <p>{result.message}</p>
      <p className="bn">দোকান আপনার পেমেন্ট যাচাই করে নিশ্চিত করবে।</p>
    </section>}

    {save}
    <p className="pay-footer"><ShieldCheck size={14} aria-hidden="true" className="heading-icon" /> You pay {invoice.shop_name} directly. BizPilot never takes or holds your money{invoice.contact_info ? ` · ${invoice.contact_info}` : ""}.</p>
  </PublicFrame>;
}

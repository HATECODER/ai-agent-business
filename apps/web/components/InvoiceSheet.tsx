"use client";

import { useState } from "react";

import type { InvoiceView } from "@/lib/agent-types";
import type { PayLinkResponse } from "@/lib/pay";
import { orderDiscount } from "@/lib/quotations";
import { ArrowLeft, Copy, Link2, MessageCircle, Printer } from "lucide-react";

import { accountFor } from "@/lib/ui-prefs";
import { AppShell } from "./shell/AppShell";
import { StateNotice } from "./ui/Notice";

import { useToast } from "./ui/Toast";

interface Props {
  workspaceName: string;
  roleLabel: string;
  state: "configuration" | "signed_out" | "denied" | "unavailable" | "not_found" | "ready";
  invoice: InvoiceView | null;
  permissions: string[];
}

const taka = (value: number) => `BDT ${value.toLocaleString("en-US")}`;

export function InvoiceSheet({ workspaceName, roleLabel, state, invoice, permissions }: Props) {
  const [notice, setNotice] = useState("");
  const [link, setLink] = useState<PayLinkResponse | null>(null);
  const [linkBusy, setLinkBusy] = useState(false);
  const toast = useToast();
  const discount = invoice ? orderDiscount(invoice.lines, invoice.total_bdt) : 0;
  const canLink = permissions.includes("finance.payment.record") && Boolean(invoice?.outstanding_bdt);

  async function createLink() {
    if (!invoice) return;
    setLinkBusy(true); setNotice("");
    try {
      const response = await fetch(`/api/bff/invoices/${encodeURIComponent(invoice.order_key)}/pay-link`, { method: "POST", credentials: "same-origin" });
      const payload = (await response.json()) as PayLinkResponse | { detail?: string };
      if (!response.ok || !("url" in payload)) { setNotice("detail" in payload && payload.detail ? payload.detail : "Could not create a pay link."); return; }
      setLink(payload);
    } catch { setNotice("Could not create a pay link."); } finally { setLinkBusy(false); }
  }

  async function copyLink() {
    if (!link) return;
    try { await navigator.clipboard.writeText(link.message); toast({ title: "Message copied", description: "Paste it to the customer with the pay link." }); }
    catch { setNotice("Copy failed. Select the text and copy it manually."); }
  }

  async function copy() {
    if (!invoice) return;
    try { await navigator.clipboard.writeText(invoice.text); toast({ title: "Invoice copied", description: "Send it to the customer yourself." }); }
    catch { setNotice("Copy failed. Select the text and copy it manually."); }
  }

  return <AppShell active="invoices" workspaceName={workspaceName} roleLabel={roleLabel} account={accountFor(state)}>
      <StateNotice state={state} subject="this invoice" title="Invoice" denied="Invoices are visible to owners, admins and finance viewers." />
      {state === "ready" && invoice && <>
        <div className="proposal-actions invoice-toolbar no-print">
          <a className="ghost-button" href="/invoices"><ArrowLeft size={16} aria-hidden="true" />All invoices</a>
          <span className="toolbar-spacer" />
          <button type="button" className="secondary-button" onClick={copy}><Copy size={16} aria-hidden="true" />Copy text</button>
          {canLink && <button type="button" className="secondary-button" disabled={linkBusy} onClick={createLink}><Link2 size={16} aria-hidden="true" />{linkBusy ? "Creating…" : "Create pay link"}</button>}
          <button type="button" className="primary-button" onClick={() => window.print()}><Printer size={16} aria-hidden="true" />Print</button>
        </div>
        {link && <section className="panel no-print pay-link-panel" aria-live="polite">
          <strong>Pay link ready (valid until {link.expires_at.slice(0, 10)})</strong>
          <p>The customer sees this bill and your bKash, Nagad or cash-on-delivery options, then tells you the transaction ID. You check it and approve before anything is recorded.</p>
          <pre className="proposal-body">{link.message}</pre>
          <div className="proposal-actions">
            <a className="primary-button" href={link.whatsapp_url} target="_blank" rel="noopener noreferrer"><MessageCircle size={16} aria-hidden="true" />Open in WhatsApp</a>
            <button type="button" className="secondary-button" onClick={copyLink}>Copy message</button>
          </div>
        </section>}
        {notice && <p className="notice error no-print" role="alert">{notice}</p>}
        <article className="panel invoice-sheet">
          <header className="page-header">
            <div>
              <span className="eyebrow">Invoice {invoice.invoice_number}</span>
              <h1>{invoice.customer_name ?? invoice.customer_key}</h1>
              <p>Order {invoice.order_key} · {invoice.order_date} · {invoice.status}</p>
            </div>
            <strong className={`invoice-due${invoice.outstanding_bdt ? "" : " paid"}`}>{invoice.outstanding_bdt ? `Due ${taka(invoice.outstanding_bdt)}` : "Paid in full"}</strong>
          </header>
          <div className="table-scroll"><table className="supplier-table">
            <thead><tr><th>#</th><th>Item</th><th>SKU</th><th>Qty</th><th>Price</th><th>Total</th></tr></thead>
            <tbody>{invoice.lines.map(line => <tr key={line.line_no}>
              <td>{line.line_no}</td><td>{line.product}</td><td>{line.sku}</td><td>{line.quantity}</td>
              <td>{taka(line.unit_price_bdt)}</td><td>{taka(line.line_total_bdt)}</td>
            </tr>)}</tbody>
            <tfoot>{discount > 0 && <tr><th colSpan={5}>Discount</th><td>−{taka(discount)}</td></tr>}<tr><th colSpan={5}>Total</th><th>{taka(invoice.total_bdt)}</th></tr></tfoot>
          </table></div>
          <h2>Payments</h2>
          {invoice.payments.length === 0 && <p>No payments recorded.</p>}
          <ul>{invoice.payments.map(payment => <li key={payment.payment_key}>{payment.paid_on} · {payment.method} · {taka(payment.amount_bdt)}</li>)}</ul>
          <pre className="proposal-body no-print">{invoice.text}</pre>
        </article>
      </>}
  </AppShell>;
}

"use client";

import { useState } from "react";

import type { InvoiceView } from "@/lib/agent-types";
import type { PayLinkResponse } from "@/lib/pay";
import { AppSidebar } from "./AppSidebar";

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
    try { await navigator.clipboard.writeText(link.message); setNotice("Message with the pay link copied."); }
    catch { setNotice("Copy failed. Select the text and copy it manually."); }
  }

  async function copy() {
    if (!invoice) return;
    try { await navigator.clipboard.writeText(invoice.text); setNotice("Copied. Send it to the customer yourself."); }
    catch { setNotice("Copy failed. Select the text and copy it manually."); }
  }

  return <div className="app-shell">
    <AppSidebar active="invoices" workspaceName={workspaceName} roleLabel={roleLabel} />
    <main className="main-content">
      {state === "signed_out" && <section className="notice warning"><strong>Sign in required</strong><span><a href="/auth/login">Sign in</a> to see this invoice.</span></section>}
      {state === "denied" && <section className="notice warning"><strong>Access denied</strong><span>Invoices are visible to owners, admins and finance viewers. <a href="/start">Choose another workspace</a></span></section>}
      {(state === "unavailable" || state === "configuration") && <section className="notice error"><strong>Invoice unavailable</strong><span>Try again in a minute.</span></section>}
      {state === "ready" && invoice && <>
        <div className="proposal-actions no-print">
          <a className="secondary-button" href="/invoices">All invoices</a>
          <button type="button" className="secondary-button" onClick={copy}>Copy text</button>
          <button type="button" className="primary-button" onClick={() => window.print()}>Print</button>
          {canLink && <button type="button" className="secondary-button" disabled={linkBusy} onClick={createLink}>{linkBusy ? "Creating…" : "Create pay link"}</button>}
        </div>
        {link && <section className="panel no-print pay-link-panel" aria-live="polite">
          <strong>Pay link ready (valid until {link.expires_at.slice(0, 10)})</strong>
          <p>The customer sees this bill and your bKash, Nagad or cash-on-delivery options, then tells you the transaction ID. You check it and approve before anything is recorded.</p>
          <pre className="proposal-body">{link.message}</pre>
          <div className="proposal-actions">
            <a className="primary-button" href={link.whatsapp_url} target="_blank" rel="noopener noreferrer">Open in WhatsApp</a>
            <button type="button" className="secondary-button" onClick={copyLink}>Copy message</button>
          </div>
        </section>}
        {notice && <p className="notice info no-print" role="status">{notice}</p>}
        <article className="panel invoice-sheet">
          <header className="page-header">
            <div>
              <span className="eyebrow">Invoice {invoice.invoice_number}</span>
              <h1>{invoice.customer_name ?? invoice.customer_key}</h1>
              <p>Order {invoice.order_key} · {invoice.order_date} · {invoice.status}</p>
            </div>
            <strong className="invoice-due">{invoice.outstanding_bdt ? `Due ${taka(invoice.outstanding_bdt)}` : "Paid in full"}</strong>
          </header>
          <table className="supplier-table">
            <thead><tr><th>#</th><th>Item</th><th>SKU</th><th>Qty</th><th>Price</th><th>Total</th></tr></thead>
            <tbody>{invoice.lines.map(line => <tr key={line.line_no}>
              <td>{line.line_no}</td><td>{line.product}</td><td>{line.sku}</td><td>{line.quantity}</td>
              <td>{taka(line.unit_price_bdt)}</td><td>{taka(line.line_total_bdt)}</td>
            </tr>)}</tbody>
            <tfoot><tr><th colSpan={5}>Total</th><th>{taka(invoice.total_bdt)}</th></tr></tfoot>
          </table>
          <h2>Payments</h2>
          {invoice.payments.length === 0 && <p>No payments recorded.</p>}
          <ul>{invoice.payments.map(payment => <li key={payment.payment_key}>{payment.paid_on} · {payment.method} · {taka(payment.amount_bdt)}</li>)}</ul>
          <pre className="proposal-body no-print">{invoice.text}</pre>
        </article>
      </>}
    </main>
  </div>;
}

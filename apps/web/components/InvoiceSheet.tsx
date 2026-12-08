"use client";

import { useState } from "react";

import type { InvoiceView } from "@/lib/agent-types";
import { AppSidebar } from "./AppSidebar";

interface Props {
  workspaceName: string;
  roleLabel: string;
  state: "configuration" | "signed_out" | "denied" | "unavailable" | "not_found" | "ready";
  invoice: InvoiceView | null;
}

const taka = (value: number) => `BDT ${value.toLocaleString("en-US")}`;

export function InvoiceSheet({ workspaceName, roleLabel, state, invoice }: Props) {
  const [notice, setNotice] = useState("");

  async function copy() {
    if (!invoice) return;
    try { await navigator.clipboard.writeText(invoice.text); setNotice("Copied. Send it to the customer yourself."); }
    catch { setNotice("Copy failed. Select the text and copy it manually."); }
  }

  return <div className="app-shell">
    <AppSidebar active="invoices" workspaceName={workspaceName} roleLabel={roleLabel} />
    <main className="main-content">
      {state === "signed_out" && <section className="notice warning"><strong>Sign in required</strong><span><a href="/auth/login">Sign in</a> to see this invoice.</span></section>}
      {state === "denied" && <section className="notice warning"><strong>Access denied</strong><span>Invoices are visible to owners, admins and finance viewers.</span></section>}
      {(state === "unavailable" || state === "configuration") && <section className="notice error"><strong>Invoice unavailable</strong><span>Try again in a minute.</span></section>}
      {state === "ready" && invoice && <>
        <div className="proposal-actions no-print">
          <a className="secondary-button" href="/invoices">All invoices</a>
          <button type="button" className="secondary-button" onClick={copy}>Copy text</button>
          <button type="button" className="primary-button" onClick={() => window.print()}>Print</button>
        </div>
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

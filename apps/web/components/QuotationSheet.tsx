"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Copy, FileCheck2, FileDown, MessageCircle, Share2, ShoppingBag, X } from "lucide-react";

import type { AgentProposal } from "@/lib/agent-types";
import { QUOTE_STATUS_NAMES, QUOTE_STATUS_TONE, type Quotation, type ShareResponse } from "@/lib/quotations";
import { detail, send } from "@/lib/send";
import { accountFor } from "@/lib/ui-prefs";
import { PROPOSAL_DECIDED, ProposalCard } from "./ProposalCard";
import { QuoteLines } from "./QuoteLines";
import { AppShell } from "./shell/AppShell";
import { StateNotice } from "./ui/Notice";
import { PageHeader } from "./ui/PageHeader";
import { useToast } from "./ui/Toast";

interface Props {
  workspaceName: string;
  roleLabel: string;
  state: "configuration" | "signed_out" | "denied" | "unavailable" | "not_found" | "ready";
  quote: Quotation | null;
  canApprove: boolean;
}

/** One approved quotation: share it, download it, or turn it into an order. */
export function QuotationSheet({ workspaceName, roleLabel, state, quote, canApprove }: Props) {
  const router = useRouter();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [link, setLink] = useState<ShareResponse | null>(null);
  const [order, setOrder] = useState<AgentProposal | null>(null);
  useEffect(() => {
    const refresh = () => router.refresh(); // an approved order shows without a reload
    window.addEventListener(PROPOSAL_DECIDED, refresh);
    return () => window.removeEventListener(PROPOSAL_DECIDED, refresh);
  }, [router]);

  async function act(action: "share" | "cancel" | "convert") {
    if (!quote || (action === "cancel" && !window.confirm(`Cancel ${quote.quote_key}? Its customer link stops working.`))) return;
    setBusy(true); setError("");
    const result = await send(`/api/bff/quotations/${quote.quote_key}/${action}`, "POST");
    setBusy(false);
    if (!result.ok) { setError(detail(result.payload, "That did not work. Try again.")); return; }
    if (action === "convert") { setOrder(result.payload as unknown as AgentProposal); return; }
    setLink(action === "share" ? result.payload as unknown as ShareResponse : null);
    router.refresh();
  }

  async function copy() {
    if (!link) return;
    try { await navigator.clipboard.writeText(link.message); toast({ title: "Message copied" }); }
    catch { setError("Copy failed. Select the text and copy it yourself."); }
  }

  const open = quote && ["approved", "sent", "accepted"].includes(quote.status);
  return <AppShell active="quotations" workspaceName={workspaceName} roleLabel={roleLabel} account={accountFor(state)}>
    <PageHeader icon={FileCheck2} eyebrow={quote?.quote_key ?? "Quotation"} title={quote?.customer_name ?? "Quotation"} back={{ href: "/quotations", label: "Quotations" }}
      actions={quote && <>
        <a className="secondary-button" href={`/api/bff/quotations/${quote.quote_key}/pdf`}><FileDown size={16} aria-hidden="true" />PDF</a>
        {canApprove && open && <button type="button" className="secondary-button" disabled={busy} onClick={() => act("share")}><Share2 size={16} aria-hidden="true" />{quote.sent_at ? "Share a new link" : "Share with customer"}</button>}
        {canApprove && (quote.status === "sent" || quote.status === "accepted") && !order && <button type="button" className="primary-button" disabled={busy} onClick={() => act("convert")}><ShoppingBag size={16} aria-hidden="true" />Make it an order</button>}
      </>} />
    <StateNotice state={state} subject="this quotation" title="Quotation" denied="Your role cannot see quotations." />
    {error && <p className="notice error" role="alert">{error}</p>}
    {link && <section className="panel pay-link-panel" aria-live="polite">
      <strong>{link.url ? `Ready to share (link works until ${link.expires_at?.slice(0, 10)})` : "Ready to share"}</strong>
      <p>{link.url ? "The customer sees the prices and can accept them on the page. A link shared earlier no longer works." : "Customer pages are not set up, so there is no link in the message. Attach the PDF yourself."} BizPilot does not send it: you do.</p>
      <pre className="proposal-body">{link.message}</pre>
      <div className="proposal-actions">
        <a className="primary-button" href={link.whatsapp_url} target="_blank" rel="noopener noreferrer"><MessageCircle size={16} aria-hidden="true" />Open in WhatsApp</a>
        <button type="button" className="secondary-button" onClick={copy}><Copy size={16} aria-hidden="true" />Copy message</button>
      </div>
    </section>}
    {order && <ProposalCard initial={order} canApprove={canApprove} />}
    {quote && <>
      <section className="panel purchase-section" aria-labelledby="quote-about">
        <h2 id="quote-about">Details <span className={`status-pill ${QUOTE_STATUS_TONE[quote.status]}`}>{QUOTE_STATUS_NAMES[quote.status]}</span></h2>
        <dl className="fact-list">
          {quote.lead_key && <div><dt>Lead</dt><dd><a href={`/leads/${quote.lead_key}`}>{quote.lead_key}</a></dd></div>}
          {quote.customer_key && <div><dt>Customer</dt><dd>{quote.customer_key}</dd></div>}
          <div><dt>Phone</dt><dd>{quote.phone_last4 ? `••• ${quote.phone_last4}` : "No phone"}</dd></div>
          <div><dt>Approved</dt><dd>{quote.created_at.slice(0, 10)}</dd></div>
          <div><dt>Valid until</dt><dd>{quote.valid_until}</dd></div>
          {quote.sent_at && <div><dt>Shared</dt><dd>{quote.sent_at.slice(0, 10)}</dd></div>}
          {quote.accepted_at && <div><dt>Accepted by customer</dt><dd>{quote.accepted_at.slice(0, 10)}</dd></div>}
          {quote.order_key && <div><dt>Order</dt><dd><a href={`/invoices/${quote.order_key}`}>{quote.order_key}</a></dd></div>}
          {quote.note && <div><dt>Note</dt><dd>{quote.note}</dd></div>}
        </dl>
      </section>
      <section className="panel purchase-section" aria-labelledby="quote-lines">
        <h2 id="quote-lines">Products</h2>
        <QuoteLines lines={quote.lines} subtotal={quote.subtotal_minor} discount={quote.discount_minor} total={quote.total_minor} />
      </section>
      {canApprove && open && <div className="page-actions"><button type="button" className="ghost-button" disabled={busy} onClick={() => act("cancel")}><X size={16} aria-hidden="true" />Cancel this quotation</button></div>}
    </>}
  </AppShell>;
}

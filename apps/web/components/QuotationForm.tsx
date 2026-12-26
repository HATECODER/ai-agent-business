"use client";

import { FormEvent, useState } from "react";
import { FileCheck2, Plus, Trash2 } from "lucide-react";

import type { AgentProposal } from "@/lib/agent-types";
import { DEFAULT_VALID_DAYS, MAX_QUOTE_LINES, money, type CatalogItem } from "@/lib/quotations";
import { detail, send } from "@/lib/send";
import { accountFor } from "@/lib/ui-prefs";
import { ProposalCard } from "./ProposalCard";
import { AppShell } from "./shell/AppShell";
import { StateNotice } from "./ui/Notice";
import { PageHeader } from "./ui/PageHeader";

interface Props {
  workspaceName: string;
  roleLabel: string;
  state: "configuration" | "signed_out" | "denied" | "unavailable" | "not_found" | "ready";
  items: CatalogItem[];
  leadKey: string;
  canApprove: boolean;
}
interface Line { id: number; sku: string; quantity: string; }

/** Pick products and quantities; the approval card then shows the server's prices and total. */
export function QuotationForm({ workspaceName, roleLabel, state, items, leadKey, canApprove }: Props) {
  const [lines, setLines] = useState<Line[]>([{ id: 1, sku: "", quantity: "1" }]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [proposal, setProposal] = useState<AgentProposal | null>(null);
  const change = (id: number, part: Partial<Line>) => setLines(list => list.map(line => line.id === id ? { ...line, ...part } : line));

  async function ask(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const who = String(form.get("who") ?? "").trim().toUpperCase();
    setBusy(true); setError("");
    const result = await send("/api/bff/quotations", "POST", {
      ...(who.startsWith("LD-") ? { lead_key: who } : { customer_key: who }),
      lines: lines.map(line => ({ sku: line.sku, quantity: Number(line.quantity) })),
      note: String(form.get("note") ?? ""), valid_days: Number(form.get("valid_days")),
    });
    setBusy(false);
    if (!result.ok) { setError(detail(result.payload, "The quotation could not be prepared.")); return; }
    setProposal(result.payload as unknown as AgentProposal);
  }

  return <AppShell active="quotations" workspaceName={workspaceName} roleLabel={roleLabel} account={accountFor(state)}>
    <PageHeader icon={FileCheck2} eyebrow="Revenue" title="New quotation" back={{ href: "/quotations", label: "Quotations" }}
      description="Prices come from your catalog. An owner or admin approves it, and can add a discount then." />
    <StateNotice state={state} subject="your catalog" title="New quotation" denied="Your role cannot prepare quotations." />
    {proposal && <>
      <ProposalCard initial={proposal} canApprove={canApprove} />
      <div className="page-actions"><button type="button" className="secondary-button" onClick={() => setProposal(null)}>Change the products</button></div>
    </>}
    {/* Hidden, not removed, so the products are still there when going back from the card. */}
    {state === "ready" && <form className="panel profile-form" onSubmit={ask} aria-label="New quotation" hidden={proposal !== null}>
      <label>Lead or customer code<input name="who" required maxLength={40} defaultValue={leadKey} placeholder="LD-1A2B3C4D or CUST-001" /></label>
      {items.length === 0 && <p>No product has a price yet. Add prices to your catalog first.</p>}
      {lines.map((line, index) => <div className="quote-line" key={line.id}>
        <label>Product {index + 1}<select required value={line.sku} onChange={event => change(line.id, { sku: event.target.value })}>
          <option value="">Choose a product</option>
          {items.map(item => <option key={item.sku} value={item.sku} disabled={lines.some(other => other.id !== line.id && other.sku === item.sku)}>
            {item.product} ({item.sku}) · {money(item.price_minor)} · {item.in_stock} in stock
          </option>)}
        </select></label>
        <label>Quantity<input type="number" required min={1} max={10000} step={1} value={line.quantity} onChange={event => change(line.id, { quantity: event.target.value })} /></label>
        {lines.length > 1 && <button type="button" className="ghost-button" aria-label={`Remove product ${index + 1}`} onClick={() => setLines(list => list.filter(other => other.id !== line.id))}><Trash2 size={16} aria-hidden="true" /></button>}
      </div>)}
      {lines.length < MAX_QUOTE_LINES && <div><button type="button" className="secondary-button" onClick={() => setLines(list => [...list, { id: Math.max(...list.map(line => line.id)) + 1, sku: "", quantity: "1" }])}><Plus size={16} aria-hidden="true" />Add product</button></div>}
      <label>Valid for (days)<input type="number" name="valid_days" required min={1} max={90} step={1} defaultValue={DEFAULT_VALID_DAYS} /></label>
      <label>Note for the customer (optional)<textarea name="note" maxLength={300} rows={2} /></label>
      {error && <p className="proposal-error" role="alert">{error}</p>}
      <div className="page-actions"><button type="submit" className="primary-button" disabled={busy || items.length === 0}>{busy ? "Preparing…" : "Review quotation"}</button></div>
    </form>}
  </AppShell>;
}

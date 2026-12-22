"use client";

import { useState } from "react";

import type { PurchaseDraft, Supplier } from "@/lib/agent-types";
import { bdt } from "@/lib/agent-types";
import { Archive, Bot, Copy, ShoppingCart } from "lucide-react";

import { accountFor } from "@/lib/ui-prefs";
import { AppShell } from "./shell/AppShell";
import { StateNotice } from "./ui/Notice";
import { PageHeader } from "./ui/PageHeader";
import { useToast } from "./ui/Toast";

interface Props {
  workspaceName: string;
  roleLabel: string;
  state: "configuration" | "signed_out" | "denied" | "unavailable" | "ready";
  suppliers: Supplier[];
  drafts: PurchaseDraft[];
}

export function PurchasesBoard({ workspaceName, roleLabel, state, suppliers, drafts }: Props) {
  const [items, setItems] = useState(drafts);
  const [showArchived, setShowArchived] = useState(false);
  const [notice, setNotice] = useState("");
  const toast = useToast();
  const visible = items.filter(d => showArchived || d.status === "draft");

  async function copy(draft: PurchaseDraft) {
    try { await navigator.clipboard.writeText(draft.text); toast({ title: `Copied ${draft.po_key}`, description: `Send it to ${draft.supplier} yourself.` }); }
    catch { setNotice("Copy failed. Select the text and copy it manually."); }
  }

  async function archive(draft: PurchaseDraft) {
    setNotice("");
    try {
      const response = await fetch(`/api/bff/purchases/${draft.id}/archive`, { method: "POST", credentials: "same-origin" });
      const payload = await response.json() as PurchaseDraft | { detail?: string };
      if (!response.ok || !("po_key" in payload)) { setNotice("detail" in payload && payload.detail ? payload.detail : "Archive failed."); return; }
      setItems(list => list.map(item => item.id === payload.id ? payload : item));
    } catch { setNotice("Archive failed."); }
  }

  return <AppShell active="purchases" workspaceName={workspaceName} roleLabel={roleLabel} account={accountFor(state)}>
      <PageHeader icon={ShoppingCart} eyebrow="Procurement" title="Purchases"
        description="Your suppliers with purchase costs, and purchase-order drafts the Procurement agent prepared and you approved. BizPilot never sends orders to suppliers and never pays: copy a draft and send it yourself."
        actions={<a className="secondary-button" href="/agents/procurement"><Bot size={16} aria-hidden="true" />Ask Procurement agent</a>} />
      <StateNotice state={state} subject="purchases" title="Purchases" denied="Purchase costs are visible to owners, admins and operations managers only." />
      {state === "ready" && <>
        {notice && <p className="notice error" role="alert">{notice}</p>}
        <section className="panel purchase-section">
          <div className="draft-filters"><h2>Purchase-order drafts</h2>
            <label className="check-filter"><input type="checkbox" checked={showArchived} onChange={e => setShowArchived(e.target.checked)} /> Show archived</label>
          </div>
          {visible.length === 0 && <p>No purchase drafts yet. Ask the Procurement agent: “Kon supplier theke ki order korbo?”</p>}
          <div className="draft-grid">
            {visible.map(draft => <article key={draft.id} className={`draft-card panel ${draft.status}`}>
              <div className="agent-card-top"><span className="status-pill drafting">{draft.po_key}</span>{draft.status === "archived" && <span className="status-pill">Archived</span>}</div>
              <h2>{draft.supplier}</h2>
              <p className="answer-meta">{draft.lines.length} lines · {bdt(draft.total_minor)} · {new Date(draft.created_at).toLocaleString("en-BD", { timeZone: "Asia/Dhaka" })}</p>
              <pre className="proposal-body">{draft.text}</pre>
              <div className="proposal-actions">
                <button type="button" className="primary-button" onClick={() => copy(draft)}><Copy size={16} aria-hidden="true" />Copy text</button>
                {draft.status === "draft" && <button type="button" className="secondary-button" onClick={() => archive(draft)}><Archive size={16} aria-hidden="true" />Archive</button>}
              </div>
            </article>)}
          </div>
        </section>
        <section className="panel purchase-section">
          <h2>Suppliers</h2>
          {suppliers.length === 0 && <p>No suppliers yet.</p>}
          {suppliers.map(supplier => <div key={supplier.supplier_key} className="supplier-block">
            <h3>{supplier.name} <span className="answer-meta">{supplier.supplier_key} · {supplier.phone || "no phone"} · lead time {supplier.lead_time_days} days{supplier.payment_terms ? ` · ${supplier.payment_terms}` : ""}</span></h3>
            <div className="table-scroll"><table className="supplier-table">
              <thead><tr><th>SKU</th><th>Product</th><th>Unit cost</th><th>Min order</th><th>In stock</th><th>Preferred</th></tr></thead>
              <tbody>{supplier.products.map(product => <tr key={product.sku} className={product.quantity <= product.low_stock_threshold ? "low" : ""}>
                <td>{product.sku}</td><td>{product.product} {product.variant}</td><td>{bdt(product.unit_cost_minor)}</td>
                <td>{product.min_order_qty}</td><td>{product.quantity}{product.quantity <= product.low_stock_threshold ? " (low)" : ""}</td><td>{product.preferred ? "Yes" : ""}</td>
              </tr>)}</tbody>
            </table></div>
          </div>)}
        </section>
      </>}
  </AppShell>;
}

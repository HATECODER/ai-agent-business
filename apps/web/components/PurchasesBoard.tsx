"use client";

import { useState } from "react";

import type { PurchaseDraft, Supplier } from "@/lib/agent-types";
import { bdt } from "@/lib/agent-types";
import { AppSidebar } from "./AppSidebar";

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
  const visible = items.filter(d => showArchived || d.status === "draft");

  async function copy(draft: PurchaseDraft) {
    try { await navigator.clipboard.writeText(draft.text); setNotice(`Copied ${draft.po_key}. Send it to ${draft.supplier} yourself.`); }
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

  return <div className="app-shell">
    <AppSidebar active="purchases" workspaceName={workspaceName} roleLabel={roleLabel} />
    <main className="main-content">
      <header className="page-header">
        <div>
          <span className="eyebrow">Procurement</span>
          <h1>Purchases</h1>
          <p>Your suppliers with purchase costs, and purchase-order drafts the Procurement agent prepared and you approved. BizPilot never sends orders to suppliers and never pays: copy a draft and send it yourself.</p>
        </div>
        <a className="secondary-button" href="/agents/procurement">Ask Procurement agent</a>
      </header>
      {state === "signed_out" && <section className="notice warning"><strong>Sign in required</strong><span><a href="/auth/login">Sign in</a> to see purchases.</span></section>}
      {state === "denied" && <section className="notice warning"><strong>Access denied</strong><span>Purchase costs are visible to owners, admins and operations managers only. <a href="/start">Choose another workspace</a></span></section>}
      {(state === "unavailable" || state === "configuration") && <section className="notice error"><strong>Purchases unavailable</strong><span>Try again in a minute.</span></section>}
      {state === "ready" && <>
        {notice && <p className="notice info" role="status">{notice}</p>}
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
                <button type="button" className="primary-button" onClick={() => copy(draft)}>Copy text</button>
                {draft.status === "draft" && <button type="button" className="secondary-button" onClick={() => archive(draft)}>Archive</button>}
              </div>
            </article>)}
          </div>
        </section>
        <section className="panel purchase-section">
          <h2>Suppliers</h2>
          {suppliers.length === 0 && <p>No suppliers yet.</p>}
          {suppliers.map(supplier => <div key={supplier.supplier_key} className="supplier-block">
            <h3>{supplier.name} <span className="answer-meta">{supplier.supplier_key} · {supplier.phone || "no phone"} · lead time {supplier.lead_time_days} days{supplier.payment_terms ? ` · ${supplier.payment_terms}` : ""}</span></h3>
            <table className="supplier-table">
              <thead><tr><th>SKU</th><th>Product</th><th>Unit cost</th><th>Min order</th><th>In stock</th><th>Preferred</th></tr></thead>
              <tbody>{supplier.products.map(product => <tr key={product.sku} className={product.quantity <= product.low_stock_threshold ? "low" : ""}>
                <td>{product.sku}</td><td>{product.product} {product.variant}</td><td>{bdt(product.unit_cost_minor)}</td>
                <td>{product.min_order_qty}</td><td>{product.quantity}{product.quantity <= product.low_stock_threshold ? " (low)" : ""}</td><td>{product.preferred ? "Yes" : ""}</td>
              </tr>)}</tbody>
            </table>
          </div>)}
        </section>
      </>}
    </main>
  </div>;
}

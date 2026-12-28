import { ArrowRight, Store } from "lucide-react";

import type { CustomerShop } from "@/lib/customer-area";
import { CustomerFrame } from "./CustomerFrame";

/** The shops this login can see as a customer. Never offers to create a business. */
export function CustomerHome({ email, shops, hasWorkspace }: { email: string; shops: CustomerShop[]; hasWorkspace: boolean }) {
  return <CustomerFrame email={email} hasWorkspace={hasWorkspace}>
    <section className="panel pay-card">
      <span className="eyebrow">Customer account</span>
      <h1>Your shops</h1>
      {shops.length === 0
        ? <div className="customer-empty">
            <Store size={22} aria-hidden="true" />
            <p>No shops yet. When a shop sends you a quotation, an invoice or an invitation link, open it while signed in and choose <strong>Save to my account</strong>.</p>
          </div>
        : <ul className="claim-list" aria-label="Your shops">
            {shops.map(shop => <li key={shop.shop_id} className="claim-row workspace-choice">
              <span className="avatar" aria-hidden="true">{shop.shop_name.slice(0, 2).toUpperCase()}</span>
              <span className="workspace-text"><strong>{shop.shop_name}</strong><small>Saved {shop.linked_at.slice(0, 10)}</small></span>
              <a className="primary-button small" href={`/my/${shop.shop_id}`} aria-label={`Open ${shop.shop_name}`}>Open<ArrowRight size={16} aria-hidden="true" /></a>
            </li>)}
          </ul>}
    </section>
  </CustomerFrame>;
}

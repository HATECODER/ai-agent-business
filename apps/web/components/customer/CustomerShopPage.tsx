import { ArrowLeft, FileText, Info, Receipt } from "lucide-react";

import { type CustomerShopView, orderLabel, quoteLabel, takaFromMinor } from "@/lib/customer-area";
import { CustomerChat } from "./CustomerChat";
import { CustomerFrame } from "./CustomerFrame";

/** One shop, as the customer sees it: only what their grants allow, as the shop's own pages show it. */
export function CustomerShopPage({ shopId, view, today }: { shopId: string; view: CustomerShopView; today: string }) {
  return <CustomerFrame email="">
    <a className="customer-back" href="/my"><ArrowLeft size={15} aria-hidden="true" />Your shops</a>
    <section className="panel pay-card">
      <span className="eyebrow">Shop</span>
      <h1>{view.shop_name}</h1>
      {view.contact_info && <p className="answer-meta">{view.contact_info}</p>}
      {!view.full_history && <p className="customer-hint"><Info size={16} aria-hidden="true" />
        You see only the quotations and invoices you saved. To see all your orders here, ask the shop for a customer invitation.</p>}
    </section>
    <section className="panel pay-card" aria-labelledby="my-quotes">
      <h2 id="my-quotes"><FileText size={18} aria-hidden="true" />Quotations</h2>
      {view.quotations.length === 0 ? <p className="answer-meta">No quotations yet.</p>
        : <ul className="customer-list">
            {view.quotations.map(quote => <li key={quote.quote_key}>
              <span><strong>{quote.can_open ? <a href={`/my/${shopId}/q/${encodeURIComponent(quote.quote_key)}`}>{quote.quote_key}</a> : quote.quote_key}</strong><small>Valid until {quote.valid_until}</small></span>
              <span className="customer-amount"><strong>{takaFromMinor(quote.total_minor)}</strong><small>{quoteLabel(quote, today)}</small></span>
            </li>)}
          </ul>}
    </section>
    <section className="panel pay-card" aria-labelledby="my-orders">
      <h2 id="my-orders"><Receipt size={18} aria-hidden="true" />Orders and invoices</h2>
      {view.orders.length === 0 ? <p className="answer-meta">No orders yet.</p>
        : <ul className="customer-list">
            {view.orders.map(order => <li key={order.order_key}>
              <span><strong>{order.can_open ? <a href={`/my/${shopId}/pay/${encodeURIComponent(order.order_key)}`}>{order.order_key}</a> : order.order_key}</strong><small>{order.order_date}</small></span>
              <span className="customer-amount"><strong>{takaFromMinor(order.total_minor)}</strong><small>{orderLabel(order)}</small></span>
            </li>)}
          </ul>}
      {[...view.quotations, ...view.orders].some(item => !item.can_open) && <p className="answer-meta">Items without a link have no open page from the shop right now. Ask the shop to send it again.</p>}
    </section>
    <CustomerChat shopId={shopId} shopName={view.shop_name} />
  </CustomerFrame>;
}

import type { InvoiceList } from "@/lib/agent-types";
import type { PaymentClaim } from "@/lib/pay";
import { AppSidebar } from "./AppSidebar";
import { PaymentClaims } from "./PaymentClaims";

interface Props {
  workspaceName: string;
  roleLabel: string;
  state: "configuration" | "signed_out" | "denied" | "unavailable" | "not_found" | "ready";
  list: InvoiceList | null;
  claims: PaymentClaim[];
  canRecord: boolean;
}

const taka = (value: number) => `BDT ${value.toLocaleString("en-US")}`;

export function InvoicesBoard({ workspaceName, roleLabel, state, list, claims, canRecord }: Props) {
  const rows = list?.invoices ?? [];
  const due = rows.reduce((sum, row) => sum + row.outstanding_bdt, 0);
  return <div className="app-shell">
    <AppSidebar active="invoices" workspaceName={workspaceName} roleLabel={roleLabel} />
    <main className="main-content">
      <header className="page-header">
        <div>
          <span className="eyebrow">Finance</span>
          <h1>Invoices</h1>
          <p>An invoice for every confirmed or delivered order, built from its line items and payments. Open one to print or copy it. Payments are recorded only when an owner or admin approves the Invoice &amp; Payment agent&apos;s proposal; BizPilot never moves money or sends invoices.</p>
        </div>
        <a className="secondary-button" href="/agents/invoice_payment">Ask Invoice &amp; Payment agent</a>
      </header>
      {state === "signed_out" && <section className="notice warning"><strong>Sign in required</strong><span><a href="/auth/login">Sign in</a> to see invoices.</span></section>}
      {state === "denied" && <section className="notice warning"><strong>Access denied</strong><span>Invoices are visible to owners, admins and finance viewers. <a href="/start">Choose another workspace</a></span></section>}
      {(state === "unavailable" || state === "configuration" || state === "not_found") && <section className="notice error"><strong>Invoices unavailable</strong><span>Try again in a minute.</span></section>}
      {state === "ready" && <PaymentClaims claims={claims} canRecord={canRecord} />}
      {state === "ready" && <section className="panel purchase-section">
        <p className="answer-meta">Up to {list?.reference_date} · {rows.length} invoices · {taka(due)} still to collect</p>
        <table className="supplier-table">
          <thead><tr><th>Invoice</th><th>Date</th><th>Customer</th><th>Total</th><th>Paid</th><th>Due</th></tr></thead>
          <tbody>{rows.map(row => <tr key={row.order_key} className={row.outstanding_bdt ? "low" : ""}>
            <td><a href={`/invoices/${encodeURIComponent(row.order_key)}`}>{row.invoice_number}</a></td>
            <td>{row.order_date}</td><td>{row.customer_key}</td><td>{taka(row.total_bdt)}</td>
            <td>{taka(row.received_bdt)}</td><td>{row.outstanding_bdt ? taka(row.outstanding_bdt) : "Paid"}</td>
          </tr>)}</tbody>
        </table>
      </section>}
    </main>
  </div>;
}

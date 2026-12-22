import type { InvoiceList } from "@/lib/agent-types";
import type { PaymentClaim } from "@/lib/pay";
import { Bot, CircleDollarSign, FileWarning, Receipt } from "lucide-react";

import { accountFor } from "@/lib/ui-prefs";
import { AppShell } from "./shell/AppShell";
import { StateNotice } from "./ui/Notice";
import { PageHeader } from "./ui/PageHeader";
import { MetricCard } from "./ui/EmptyState";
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
  return <AppShell active="invoices" workspaceName={workspaceName} roleLabel={roleLabel} account={accountFor(state)}>
      <PageHeader icon={Receipt} eyebrow="Finance" title="Invoices"
        description="An invoice for every confirmed or delivered order, built from its line items and payments. Open one to print or copy it. Payments are recorded only when an owner or admin approves the Invoice & Payment agent's proposal; BizPilot never moves money or sends invoices."
        actions={<a className="secondary-button" href="/agents/invoice_payment"><Bot size={16} aria-hidden="true" />Ask Invoice &amp; Payment agent</a>} />
      <StateNotice state={state} subject="invoices" title="Invoices" denied="Invoices are visible to owners, admins and finance viewers." />
      {state === "ready" && <PaymentClaims claims={claims} canRecord={canRecord} />}
      {state === "ready" && <section className="metric-grid" aria-label="Invoice summary">
        <MetricCard label="Invoices" value={rows.length} icon={Receipt} tone="brand" hint={`Up to ${list?.reference_date ?? ""}`} />
        <MetricCard label="Still to collect" value={taka(due)} icon={CircleDollarSign} tone={due ? "warning" : "neutral"} />
        <MetricCard label="Unpaid invoices" value={rows.filter(row => row.outstanding_bdt > 0).length} icon={FileWarning} tone={due ? "warning" : "neutral"} />
      </section>}
      {state === "ready" && <section className="panel purchase-section">
        <div className="table-scroll"><table className="supplier-table">
          <thead><tr><th>Invoice</th><th>Date</th><th>Customer</th><th>Total</th><th>Paid</th><th>Due</th></tr></thead>
          <tbody>{rows.map(row => <tr key={row.order_key} className={row.outstanding_bdt ? "low" : ""}>
            <td><a href={`/invoices/${encodeURIComponent(row.order_key)}`}>{row.invoice_number}</a></td>
            <td>{row.order_date}</td><td>{row.customer_key}</td><td>{taka(row.total_bdt)}</td>
            <td>{taka(row.received_bdt)}</td><td>{row.outstanding_bdt ? <span className="status low_stock">{taka(row.outstanding_bdt)}</span> : <span className="status in_stock">Paid</span>}</td>
          </tr>)}</tbody>
        </table></div>
      </section>}
  </AppShell>;
}

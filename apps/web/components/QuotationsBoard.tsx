import { Bot, FileCheck2, Plus } from "lucide-react";

import { taka } from "@/lib/dashboard";
import { QUOTE_STATUS_NAMES, QUOTE_STATUS_TONE, type QuotationRow } from "@/lib/quotations";
import { accountFor } from "@/lib/ui-prefs";
import { AppShell } from "./shell/AppShell";
import { EmptyState } from "./ui/EmptyState";
import { StateNotice } from "./ui/Notice";
import { PageHeader } from "./ui/PageHeader";

interface Props {
  workspaceName: string;
  roleLabel: string;
  state: "configuration" | "signed_out" | "denied" | "unavailable" | "not_found" | "ready";
  quotations: QuotationRow[];
  canAsk: boolean;
}

/** Every quotation, newest first. A quotation waiting for approval is on the Approvals page. */
export function QuotationsBoard({ workspaceName, roleLabel, state, quotations, canAsk }: Props) {
  return <AppShell active="quotations" workspaceName={workspaceName} roleLabel={roleLabel} account={accountFor(state)}>
    <PageHeader icon={FileCheck2} eyebrow="Revenue" title="Quotations"
      description="Prices come from your catalog and stay fixed once you approve. You share each quotation yourself."
      actions={state === "ready" && canAsk && <>
        <a className="primary-button" href="/quotations/new"><Plus size={16} aria-hidden="true" />New quotation</a>
        <a className="secondary-button" href="/agents/quotation"><Bot size={16} aria-hidden="true" />Ask Quotation agent</a>
      </>} />
    <StateNotice state={state} subject="quotations" title="Quotations" denied="Your role cannot see quotations." />
    {state === "ready" && quotations.length === 0 && <div className="panel"><EmptyState icon={FileCheck2} title="No quotations yet">Make one for a lead or a customer. It appears here after approval.</EmptyState></div>}
    {quotations.length > 0 && <section className="panel purchase-section" aria-label="All quotations"><div className="table-scroll" tabIndex={0} role="region" aria-label="Quotations table"><table className="supplier-table">
      <thead><tr><th>Quotation</th><th>For</th><th>Status</th><th>Valid until</th><th className="number">Total</th></tr></thead>
      <tbody>{quotations.map(row => <tr key={row.quote_key}>
        <td><a href={`/quotations/${row.quote_key}`}>{row.quote_key}</a></td>
        <td>{row.customer_name}</td>
        <td><span className={`status-pill ${QUOTE_STATUS_TONE[row.status]}`}>{QUOTE_STATUS_NAMES[row.status]}</span></td>
        <td>{row.valid_until}</td><td className="number">{taka(row.total_bdt)}</td>
      </tr>)}</tbody>
    </table></div></section>}
  </AppShell>;
}

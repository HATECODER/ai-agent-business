import type { Metadata } from "next";
import { InvoicesBoard } from "@/components/InvoicesBoard";
import { loadInvoicesWorkspace } from "@/lib/bff";

export const metadata: Metadata = { title: "Invoices · BizPilot" };

export const dynamic = "force-dynamic";

export default async function InvoicesPage() {
  const result = await loadInvoicesWorkspace();
  const ready = result.state === "ready";
  return <InvoicesBoard
    workspaceName={result.workspaceName}
    roleLabel={ready ? result.workspace.role : "Session unavailable"}
    state={result.state}
    list={ready ? result.list : null}
    claims={ready ? result.claims : []}
    canRecord={ready && result.workspace.permissions.includes("finance.payment.record")}
  />;
}

import type { Metadata } from "next";

import { QuotationsBoard } from "@/components/QuotationsBoard";
import { loadPage } from "@/lib/bff";
import type { QuotationList } from "@/lib/quotations";

export const metadata: Metadata = { title: "Quotations · BizPilot" };

export const dynamic = "force-dynamic";

export default async function QuotationsPage() {
  const result = await loadPage<QuotationList>("/api/v1/quotations");
  const ready = result.state === "ready";
  return <QuotationsBoard
    workspaceName={result.workspaceName}
    roleLabel={ready ? result.workspace.role : "Session unavailable"}
    state={result.state}
    quotations={ready ? result.view.quotations : []}
    canAsk={ready && result.workspace.permissions.includes("leads.log")}
  />;
}

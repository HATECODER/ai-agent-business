import type { Metadata } from "next";
import { PurchasesBoard } from "@/components/PurchasesBoard";
import { loadPurchasesWorkspace } from "@/lib/bff";

export const metadata: Metadata = { title: "Purchases · BizPilot" };

export const dynamic = "force-dynamic";

export default async function PurchasesPage() {
  const result = await loadPurchasesWorkspace();
  const ready = result.state === "ready";
  return <PurchasesBoard
    workspaceName={result.workspaceName}
    roleLabel={ready ? result.workspace.role : "Session unavailable"}
    state={result.state}
    suppliers={ready ? result.view.suppliers : []}
    drafts={ready ? result.view.drafts : []}
  />;
}

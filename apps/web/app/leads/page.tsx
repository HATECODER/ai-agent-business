import type { Metadata } from "next";

import { LeadsBoard } from "@/components/LeadsBoard";
import { loadPage } from "@/lib/bff";
import type { LeadList } from "@/lib/leads";

export const metadata: Metadata = { title: "Leads · BizPilot" };

export const dynamic = "force-dynamic";

export default async function LeadsPage() {
  const result = await loadPage<LeadList>("/api/v1/leads");
  const ready = result.state === "ready";
  return <LeadsBoard
    workspaceName={result.workspaceName}
    roleLabel={ready ? result.workspace.role : "Session unavailable"}
    state={result.state}
    list={ready ? result.view : null}
    canManage={ready && result.workspace.permissions.includes("leads.manage")}
  />;
}

import type { Metadata } from "next";
import { ApprovalsBoard } from "@/components/ApprovalsBoard";
import { approvableActions } from "@/lib/agent-types";
import { loadApprovals } from "@/lib/bff";

export const metadata: Metadata = { title: "Approvals · BizPilot" };

export const dynamic = "force-dynamic";

export default async function ApprovalsPage() {
  const result = await loadApprovals();
  const ready = result.state === "ready";
  return <ApprovalsBoard
    workspaceName={result.workspaceName}
    roleLabel={ready ? result.workspace.role : "Session unavailable"}
    state={result.state}
    proposals={ready ? result.proposals : []}
    visible={ready ? result.visible : false}
    approvable={ready ? approvableActions(result.workspace.permissions) : []}
    now={new Date().toISOString()}
  />;
}

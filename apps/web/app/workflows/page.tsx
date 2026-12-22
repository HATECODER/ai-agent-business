import type { Metadata } from "next";
import { WorkflowsBoard } from "@/components/WorkflowsBoard";
import { approvableActions } from "@/lib/agent-types";
import { loadWorkflowsWorkspace } from "@/lib/bff";

export const metadata: Metadata = { title: "Workflows · BizPilot" };

export const dynamic = "force-dynamic";

export default async function WorkflowsPage() {
  const result = await loadWorkflowsWorkspace();
  const ready = result.state === "ready";
  return <WorkflowsBoard
    workspaceName={result.workspaceName}
    roleLabel={ready ? result.workspace.role : "Session unavailable"}
    state={result.state}
    rules={ready ? result.list.rules : []}
    canManage={ready && result.list.can_manage}
    approvable={ready ? approvableActions(result.workspace.permissions) : []}
  />;
}

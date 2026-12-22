import type { Metadata } from "next";
import { AgentsHub } from "@/components/AgentsHub";
import { loadAgentsWorkspace } from "@/lib/bff";

export const metadata: Metadata = { title: "AI Agents · BizPilot" };

export const dynamic = "force-dynamic";

export default async function AgentsPage() {
  const result = await loadAgentsWorkspace();
  const ready = result.state === "ready";
  return <AgentsHub
    workspaceName={result.workspaceName}
    roleLabel={ready ? result.workspace.role : "Session unavailable"}
    state={result.state}
    agents={ready ? result.agents : []}
  />;
}

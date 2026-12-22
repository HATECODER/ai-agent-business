import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { AgentChat } from "@/components/AgentChat";
import { AGENT_ID_PATTERN, approvableActions } from "@/lib/agent-types";
import { loadAgentsWorkspace, loadConversations } from "@/lib/bff";

export const metadata: Metadata = { title: "Agent chat · BizPilot" };

export const dynamic = "force-dynamic";

export default async function AgentPage({ params }: { params: Promise<{ agentId: string }> }) {
  const { agentId } = await params;
  if (!AGENT_ID_PATTERN.test(agentId)) notFound();
  const result = await loadAgentsWorkspace();
  const ready = result.state === "ready";
  const agent = ready ? result.agents.find(item => item.id === agentId) : undefined;
  if (ready && !agent) notFound();
  const conversations = ready && agent?.available ? await loadConversations(agentId) : [];
  return <AgentChat
    workspaceName={result.workspaceName}
    roleLabel={ready ? result.workspace.role : "Session unavailable"}
    ready={ready}
    agent={agent ?? null}
    conversations={conversations}
    approvable={ready ? approvableActions(result.workspace.permissions) : []}
  />;
}

import type { Metadata } from "next";
import { AgentChat } from "@/components/AgentChat";
import { ASSISTANT_ID, approvableActions, type AgentCard } from "@/lib/agent-types";
import { loadAgentsWorkspace, loadConversations } from "@/lib/bff";

export const metadata: Metadata = { title: "Assistant · BizPilot" };

export const dynamic = "force-dynamic";

/** The BizPilot Assistant: one chat box that hands each question to the right agent. */
export default async function AssistantPage({ searchParams }: { searchParams: Promise<{ q?: string | string[] }> }) {
  const { q } = await searchParams;
  const initialMessage = typeof q === "string" ? q.slice(0, 500) : undefined;
  const result = await loadAgentsWorkspace();
  const ready = result.state === "ready";
  const open = ready ? result.agents.filter(agent => agent.available) : [];
  // One starter question from each of up to six agents the user can open.
  const examples = open.filter(agent => agent.examples.length > 0).slice(0, 6).map(agent => agent.examples[0]);
  const assistant: AgentCard = {
    id: ASSISTANT_ID, group: "operations", name_en: "BizPilot Assistant", name_bn: "বিজপাইলট অ্যাসিস্ট্যান্ট",
    description: "Ask anything about your business. Each question goes to the right agent, which answers from your data.",
    status: "live", available: open.length > 0, examples, data_needed: "",
  };
  const conversations = ready && open.length > 0 ? await loadConversations(ASSISTANT_ID) : [];
  return <AgentChat
    workspaceName={result.workspaceName}
    roleLabel={ready ? result.workspace.role : "Session unavailable"}
    ready={ready}
    agent={assistant}
    conversations={conversations}
    approvable={ready ? approvableActions(result.workspace.permissions) : []}
    initialMessage={ready ? initialMessage : undefined}
    assistant={{ agentNames: Object.fromEntries(open.map(agent => [agent.id, agent.name_en])) }}
  />;
}

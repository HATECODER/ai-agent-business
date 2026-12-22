import type { AgentProposal } from "./agent-types.ts";

/** "Expires in 3 days" / "Expires today" / "Expired", from the server's expiry time. */
export function expiryLabel(expiresAt: string, now: Date): string {
  const ms = new Date(expiresAt).getTime() - now.getTime();
  if (Number.isNaN(ms)) return "";
  if (ms <= 0) return "Expired";
  const hours = Math.floor(ms / 3_600_000);
  if (hours < 24) return hours <= 1 ? "Expires within an hour" : `Expires in ${hours} hours`;
  const days = Math.floor(hours / 24);
  return `Expires in ${days} day${days === 1 ? "" : "s"}`;
}

/** Proposals grouped by the agent that made them, groups ordered by their oldest proposal. */
export function byAgent(proposals: AgentProposal[]): { agentId: string; items: AgentProposal[] }[] {
  const groups = new Map<string, AgentProposal[]>();
  for (const item of [...proposals].sort((a, b) => a.created_at.localeCompare(b.created_at))) {
    groups.set(item.agent_id, [...(groups.get(item.agent_id) ?? []), item]);
  }
  return [...groups].map(([agentId, items]) => ({ agentId, items }));
}

"use client";

import type { AgentReply, ProposalAction } from "@/lib/agent-types";
import { ProposalCard } from "../ProposalCard";
import { Notice } from "../ui/Notice";
import { RichText } from "./RichText";
import { Typewriter } from "./Typewriter";
import type { Exchange } from "./useChat";

const MODE_LABELS: Record<AgentReply["mode"], string> = {
  ai: "AI + verified tools",
  policy: "Safety rule",
  offline: "Offline answer (AI unavailable)",
  deterministic: "Deterministic",
};

export function TypingIndicator() {
  return <div className="bubble agent pending">
    <span className="typing-dots" aria-hidden="true"><i /><i /><i /></span>
    Checking your business data…
  </div>;
}

interface Props {
  exchanges: Exchange[];
  approvable: ProposalAction[];
  /** Assistant mode: agent id → name, to say which agent answered. */
  agentNames?: Record<string, string>;
  compact?: boolean;
}

/** The question/answer list used by the chat page and the drawer. */
export function ChatMessages({ exchanges, approvable, agentNames, compact }: Props) {
  return <>{exchanges.map((item, index) => <div key={index} className="chat-exchange">
    {item.question && <div className="bubble user">{item.question}</div>}
    {!item.reply && !item.error && <TypingIndicator />}
    {item.error && <Notice tone="error" title="Answer unavailable">{item.error}</Notice>}
    {item.reply && <div className="bubble agent">
      <div className="answer-text">{item.fresh ? <Typewriter text={item.reply.answer} /> : <div className="rich-text"><RichText text={item.reply.answer} /></div>}</div>
      {item.reply.sources.length > 0 && <dl className="source-chips">{item.reply.sources.map((source, i) => <div key={`${source.label}-${i}`}><dt>Source</dt><dd>{source.value}</dd></div>)}</dl>}
      {item.reply.proposals.map(proposal => <ProposalCard key={proposal.id} initial={proposal} canApprove={approvable.includes(proposal.action_type)} />)}
      {agentNames && agentNames[item.reply.agent_id] && <p className="answer-meta">Answered by <a href={`/agents/${item.reply.agent_id}`}>{agentNames[item.reply.agent_id]}</a>{compact ? "" : " · open it to keep going with that agent"}</p>}
      {!compact && <p className="answer-meta">Data date: {item.reply.reference_date} · {item.reply.language} · {MODE_LABELS[item.reply.mode] ?? item.reply.mode}</p>}
    </div>}
  </div>)}</>;
}

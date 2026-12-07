"use client";

import { FormEvent, useState } from "react";

import type { AgentCard, AgentProposal, AgentReply, ChatTurn, ConversationDetail, ConversationSummary, ProposalAction } from "@/lib/agent-types";
import { MAX_HISTORY_TURNS, MAX_MESSAGE_CHARS, STATUS_LABELS } from "@/lib/agent-types";
import { AppSidebar } from "./AppSidebar";

interface Props {
  workspaceName: string;
  roleLabel: string;
  ready: boolean;
  agent: AgentCard | null;
  approvable: ProposalAction[];
  conversations: ConversationSummary[];
}

interface Exchange { question: string; reply?: AgentReply; error?: string; }

const ACTION_LABELS: Record<AgentProposal["action_type"], string> = {
  create_task: "Create task",
  save_draft: "Save draft",
  update_task: "Update task",
  adjust_stock: "Adjust stock",
};

const STOCK_REASON_LABELS: Record<string, string> = {
  restock_received: "Restock received",
  customer_return: "Customer return",
  damaged: "Damaged",
  lost: "Lost or missing",
  count_correction: "Stock count correction",
};

const TASK_CHANGE_LABELS: Record<string, string> = {
  complete: "Mark as completed",
  start: "Mark as in progress",
  reassign: "Reassign",
  reschedule: "Change due date",
};

function dueText(value: unknown): string {
  return typeof value === "string" && value ? `Due: ${value}` : "No due date";
}

function proposalSummary(proposal: AgentProposal): { title: string; detail: string } {
  const payload = proposal.payload;
  const title = typeof payload.title === "string" ? payload.title : ACTION_LABELS[proposal.action_type];
  if (proposal.action_type === "create_task") {
    const owner = typeof payload.assignee === "string" && payload.assignee ? payload.assignee : "Unassigned";
    return { title, detail: `Priority: ${String(payload.priority ?? "medium")} · Category: ${String(payload.category ?? "general")}
Assignee: ${owner} · ${dueText(payload.due_date)}` };
  }
  if (proposal.action_type === "adjust_stock") {
    const before = Number(payload.quantity_before ?? 0);
    const change = Number(payload.quantity_change ?? 0);
    return {
      title: `${String(payload.sku ?? "Stock")}${payload.location ? ` · ${String(payload.location)}` : ""}`,
      detail: `${STOCK_REASON_LABELS[String(payload.reason)] ?? String(payload.reason ?? "")}: ${change > 0 ? "+" : ""}${change} units
Stock ${before} → ${before + change}${payload.note ? `
Note: ${String(payload.note)}` : ""}`,
    };
  }
  if (proposal.action_type === "update_task") {
    const change = String(payload.change ?? "");
    const what = change === "reassign" ? ` → ${String(payload.assignee ?? "")}`
      : change === "reschedule" ? ` → ${String(payload.due_date ?? "")}` : "";
    return {
      title: `${String(payload.task_key ?? "Task")}${payload.task_title ? ` · ${String(payload.task_title)}` : ""}`,
      detail: `${TASK_CHANGE_LABELS[change] ?? change}${what}`,
    };
  }
  return { title, detail: `${String(payload.kind ?? "draft")}${payload.channel ? ` · ${String(payload.channel)}` : ""}\n\n${String(payload.body ?? "")}` };
}

function ProposalCard({ initial, canApprove }: { initial: AgentProposal; canApprove: boolean }) {
  const [proposal, setProposal] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const summary = proposalSummary(proposal);

  async function decide(decision: "approve" | "reject") {
    setBusy(true); setError("");
    try {
      const response = await fetch(`/api/bff/proposals/${proposal.id}/${decision}`, { method: "POST", credentials: "same-origin" });
      const payload = await response.json() as AgentProposal | { detail?: string };
      if (!response.ok || !("status" in payload)) {
        setError("detail" in payload && payload.detail ? payload.detail : "Decision failed.");
        return;
      }
      setProposal(payload);
    } catch { setError("Decision failed."); } finally { setBusy(false); }
  }

  return <div className={`proposal-card ${proposal.status}`}>
    <div className="proposal-card-head">
      <span className="eyebrow">{ACTION_LABELS[proposal.action_type]} · waiting for approval</span>
      <span className={`status-pill ${proposal.status}`}>{proposal.status}</span>
    </div>
    <strong>{summary.title}</strong>
    <pre className="proposal-body">{summary.detail}</pre>
    {proposal.status === "succeeded" && <p className="proposal-done">Approved and saved. {proposal.action_type === "save_draft" ? "It is a draft only; nothing was sent or published." : proposal.action_type === "update_task" ? "The task was updated." : proposal.action_type === "adjust_stock" ? "Stock was updated and the change was recorded." : ""}</p>}
    {proposal.status === "rejected" && <p className="proposal-done">Rejected. Nothing was changed.</p>}
    {error && <p className="proposal-error" role="alert">{error}</p>}
    {proposal.status === "pending" && (canApprove
      ? <div className="proposal-actions">
          <button type="button" className="primary-button" disabled={busy} onClick={() => decide("approve")}>Approve</button>
          <button type="button" className="secondary-button" disabled={busy} onClick={() => decide("reject")}>Reject</button>
        </div>
      : <p className="proposal-done">An owner or manager must approve this.</p>)}
  </div>;
}

function exchangesFrom(detail: ConversationDetail): Exchange[] {
  const items: Exchange[] = [];
  for (const message of detail.messages) {
    if (message.role === "user") { items.push({ question: message.content }); continue; }
    const last = items[items.length - 1];
    const meta = message.metadata;
    const reply: AgentReply = {
      agent_id: detail.agent_id, conversation_id: detail.id, answer: message.content,
      language: meta.language ?? "English", mode: meta.mode ?? "ai",
      reference_date: meta.reference_date ?? "", sources: meta.sources ?? [],
      proposals: meta.proposals ?? [], limitations: [],
    };
    if (last && !last.reply) last.reply = reply; else items.push({ question: "", reply });
  }
  return items;
}

export function AgentChat({ workspaceName, roleLabel, ready, agent, approvable, conversations }: Props) {
  const [message, setMessage] = useState("");
  const [exchanges, setExchanges] = useState<Exchange[]>([]);
  const [loading, setLoading] = useState(false);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [recent, setRecent] = useState<ConversationSummary[]>(conversations);
  const [historyError, setHistoryError] = useState("");

  function newChat() { setConversationId(null); setExchanges([]); setHistoryError(""); }

  async function openConversation(id: string) {
    if (loading) return;
    setHistoryError("");
    try {
      const response = await fetch(`/api/bff/conversations/${id}`, { credentials: "same-origin" });
      const payload = await response.json() as ConversationDetail | { detail?: string };
      if (!response.ok || !("messages" in payload)) { setHistoryError("That chat could not be loaded."); return; }
      setConversationId(payload.id);
      setExchanges(exchangesFrom(payload));
    } catch { setHistoryError("That chat could not be loaded."); }
  }

  function history(): ChatTurn[] {
    const turns: ChatTurn[] = [];
    for (const item of exchanges) {
      if (!item.reply) continue;
      turns.push({ role: "user", content: item.question }, { role: "assistant", content: item.reply.answer.slice(0, 4000) });
    }
    return turns.slice(-MAX_HISTORY_TURNS);
  }

  async function send(event: FormEvent) {
    event.preventDefault();
    const question = message.trim();
    if (!ready || !agent || question.length < 2 || loading) return;
    setLoading(true); setMessage("");
    const index = exchanges.length;
    setExchanges(items => [...items, { question }]);
    try {
      const response = await fetch(`/api/bff/agents/${agent.id}/chat`, {
        method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(conversationId ? { message: question, conversation_id: conversationId } : { message: question, history: history() }),
      });
      const payload = await response.json() as AgentReply | { detail?: string };
      if (response.ok && "answer" in payload && payload.conversation_id && payload.conversation_id !== conversationId) {
        const id = payload.conversation_id;
        setConversationId(id);
        setRecent(items => [{ id, agent_id: payload.agent_id, title: question.slice(0, 80), updated_at: new Date().toISOString() }, ...items.filter(item => item.id !== id)]);
      }
      setExchanges(items => items.map((item, i) => i !== index ? item
        : !response.ok || !("answer" in payload)
          ? { ...item, error: "detail" in payload && payload.detail ? payload.detail : "Agent unavailable." }
          : { ...item, reply: payload }));
    } catch {
      setExchanges(items => items.map((item, i) => i === index ? { ...item, error: "Agent unavailable." } : item));
    } finally { setLoading(false); }
  }

  return <div className="app-shell">
    <AppSidebar active="agents" workspaceName={workspaceName} roleLabel={roleLabel} />
    <main className="main-content">
      <header className="page-header">
        <div>
          <a className="back-link" href="/agents">← All agents</a>
          <span className="eyebrow">{agent ? STATUS_LABELS[agent.status] : "AI agent"}</span>
          <h1>{agent?.name_en ?? "Agent"} <span className="bn">{agent?.name_bn}</span></h1>
          <p>{agent?.description ?? "Sign in to open this agent."}</p>
        </div>
      </header>
      {!ready && <section className="notice warning"><strong>Secure merchant session required</strong><span>Sign in and load the workspace before chatting. <a href="/auth/login">Sign in</a></span></section>}
      {agent && !agent.available && <section className="notice warning"><strong>Not available</strong><span>{agent.status === "planned" ? `Coming soon. Needs: ${agent.data_needed}` : "Your role cannot use this agent."}</span></section>}
      <div className="chat-layout">
      <aside className="chat-history panel" aria-label="Recent chats">
        <button type="button" className="secondary-button" onClick={newChat} disabled={loading}>+ New chat</button>
        <span className="eyebrow">Recent chats</span>
        {recent.length === 0 && <p className="muted-small">Your saved chats with this agent appear here.</p>}
        <ul>{recent.map(item => <li key={item.id}><button type="button" className={item.id === conversationId ? "active" : ""} onClick={() => openConversation(item.id)}>{item.title}</button></li>)}</ul>
        {historyError && <p className="proposal-error" role="alert">{historyError}</p>}
      </aside>
      <section className="chat-panel panel">
        <div className="chat-thread" aria-live="polite">
          {exchanges.length === 0 && <div className="empty-state">
            <h3>Ask in English, বাংলা or Banglish</h3>
            <p>Numbers come from your data. Anything that changes data waits for your approval.</p>
            {agent && <div className="prompt-list">{agent.examples.map(example => <button key={example} type="button" onClick={() => setMessage(example)}>{example}</button>)}</div>}
          </div>}
          {exchanges.map((item, index) => <div key={index} className="chat-exchange">
            {item.question && <div className="bubble user">{item.question}</div>}
            {!item.reply && !item.error && <div className="bubble agent pending">Checking your business data…</div>}
            {item.error && <div className="notice error" role="alert"><strong>Answer unavailable</strong><span>{item.error}</span></div>}
            {item.reply && <div className="bubble agent">
              <p className="answer-text">{item.reply.answer}</p>
              {item.reply.sources.length > 0 && <dl className="source-chips">{item.reply.sources.map((source, i) => <div key={`${source.label}-${i}`}><dt>Source</dt><dd>{source.value}</dd></div>)}</dl>}
              {item.reply.proposals.map(proposal => <ProposalCard key={proposal.id} initial={proposal} canApprove={approvable.includes(proposal.action_type)} />)}
              <p className="answer-meta">Data date: {item.reply.reference_date} · {item.reply.language} · {item.reply.mode === "ai" ? "AI + verified tools" : item.reply.mode === "policy" ? "Safety rule" : "Deterministic"}</p>
            </div>}
          </div>)}
        </div>
        <form className="chat-compose" onSubmit={send}>
          <label className="sr-only" htmlFor="agent-message">Message</label>
          <textarea id="agent-message" value={message} maxLength={MAX_MESSAGE_CHARS} rows={2}
            placeholder="Type your question… (e.g. Kon product er stock kom?)"
            onChange={event => setMessage(event.target.value)}
            onKeyDown={event => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); event.currentTarget.form?.requestSubmit(); } }} />
          <button className="primary-button" disabled={!ready || !agent?.available || loading || message.trim().length < 2}>{loading ? "Thinking…" : "Send"}</button>
        </form>
      </section>
      </div>
    </main>
  </div>;
}

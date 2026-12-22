"use client";

import { FormEvent, useEffect, useRef, useState } from "react";

import type { AgentCard, ConversationSummary, ProposalAction } from "@/lib/agent-types";
import { MAX_MESSAGE_CHARS, STATUS_LABELS } from "@/lib/agent-types";
import { ArrowUp, Bot, MessageSquarePlus, Sparkles } from "lucide-react";

import { AppShell } from "./shell/AppShell";
import { ChatMessages } from "./chat/ChatMessages";
import { useChat } from "./chat/useChat";
import { Notice } from "./ui/Notice";
import { PageHeader } from "./ui/PageHeader";

interface Props {
  workspaceName: string;
  roleLabel: string;
  ready: boolean;
  agent: AgentCard | null;
  approvable: ProposalAction[];
  conversations: ConversationSummary[];
  /** Assistant mode: chat with the router, name the agent that answered each turn. */
  assistant?: { agentNames: Record<string, string> };
  /** A question to place in the message box (from a dashboard suggestion); the user still presses Send. */
  initialMessage?: string;
}

export function AgentChat({ workspaceName, roleLabel, ready, agent, approvable, conversations, assistant, initialMessage }: Props) {
  const chatPath = assistant ? "/api/bff/assistant/chat" : `/api/bff/agents/${agent?.id ?? ""}/chat`;
  const chat = useChat(chatPath, conversations);
  const [message, setMessage] = useState(initialMessage ?? "");
  const endRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (chat.exchanges.length) endRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [chat.exchanges]);

  async function send(event: FormEvent) {
    event.preventDefault();
    const question = message.trim();
    if (!ready || !agent || question.length < 2 || chat.loading) return;
    setMessage("");
    await chat.send(question);
    inputRef.current?.focus();
  }

  function pick(example: string) { setMessage(example); inputRef.current?.focus(); }

  return <AppShell active={assistant ? "copilot" : "agents"} workspaceName={workspaceName} roleLabel={roleLabel} account={ready ? "signed_in" : "signed_out"}>
      <PageHeader icon={assistant ? Sparkles : Bot} eyebrow={agent ? STATUS_LABELS[agent.status] : "AI agent"}
        back={assistant ? undefined : { href: "/agents", label: "All agents" }}
        title={<>{agent?.name_en ?? "Agent"} <span className="bn">{agent?.name_bn}</span></>}
        description={agent?.description ?? "Sign in to open this agent."} />
      {!ready && <Notice tone="warning" title="Secure merchant session required">Sign in and load the workspace before chatting. <a href="/auth/login">Sign in</a></Notice>}
      {ready && agent && !agent.available && <Notice tone="warning" title="Not available">{agent.status === "planned" ? `Coming soon. Needs: ${agent.data_needed}` : "Your role cannot use this agent."}</Notice>}
      <div className="chat-layout">
      <aside className="chat-history panel" aria-label="Recent chats">
        <button type="button" className="secondary-button" onClick={chat.newChat} disabled={chat.loading}><MessageSquarePlus size={16} aria-hidden="true" />New chat</button>
        <span className="eyebrow">Recent chats</span>
        {chat.recent.length === 0 && <p className="muted-small">Your saved chats {assistant ? "with the Assistant" : "with this agent"} appear here.</p>}
        <ul>{chat.recent.map(item => <li key={item.id}><button type="button" className={item.id === chat.conversationId ? "active" : ""} onClick={() => chat.openConversation(item.id)}>{item.title}</button></li>)}</ul>
        {chat.historyError && <p className="proposal-error" role="alert">{chat.historyError}</p>}
      </aside>
      <section className="chat-panel panel">
        <div className="chat-thread" aria-live="polite">
          {chat.exchanges.length === 0 && <div className="empty-state">
            <span className="empty-icon" aria-hidden="true">{assistant ? <Sparkles size={22} /> : <Bot size={22} />}</span>
            <h3>Ask in English, বাংলা or Banglish</h3>
            <p>Numbers come from your data. Anything that changes data waits for your approval.</p>
            {agent && <div className="prompt-list">{agent.examples.map(example => <button key={example} type="button" onClick={() => pick(example)}>{example}</button>)}</div>}
          </div>}
          <ChatMessages exchanges={chat.exchanges} approvable={approvable} agentNames={assistant?.agentNames} />
          <div ref={endRef} />
        </div>
        <form className="chat-compose" onSubmit={send}>
          <label className="sr-only" htmlFor="agent-message">Message</label>
          <textarea id="agent-message" ref={inputRef} value={message} maxLength={MAX_MESSAGE_CHARS} rows={1}
            placeholder="Type your question… (e.g. Kon product er stock kom?)"
            onChange={event => setMessage(event.target.value)}
            onKeyDown={event => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); event.currentTarget.form?.requestSubmit(); } }} />
          <button className="primary-button" disabled={!ready || !agent?.available || chat.loading || message.trim().length < 2}>
            {chat.loading ? "Thinking…" : <><ArrowUp size={16} aria-hidden="true" />Send</>}
          </button>
        </form>
        <p className="compose-hint">Enter to send · Shift+Enter for a new line · {message.length}/{MAX_MESSAGE_CHARS}</p>
      </section>
      </div>
  </AppShell>;
}

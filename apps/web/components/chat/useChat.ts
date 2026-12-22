"use client";

import { useState } from "react";

import type { AgentReply, ChatTurn, ConversationDetail, ConversationSummary } from "@/lib/agent-types";
import { MAX_HISTORY_TURNS } from "@/lib/agent-types";

/** One question and its answer. `fresh` marks answers that arrived in this visit, so they animate in. */
export interface Exchange { question: string; reply?: AgentReply; error?: string; fresh?: boolean; }

function exchangesFrom(detail: ConversationDetail): Exchange[] {
  const items: Exchange[] = [];
  for (const message of detail.messages) {
    if (message.role === "user") { items.push({ question: message.content }); continue; }
    const last = items[items.length - 1];
    const meta = message.metadata;
    const reply: AgentReply = {
      agent_id: meta.agent_id ?? detail.agent_id, conversation_id: detail.id, answer: message.content,
      language: meta.language ?? "English", mode: meta.mode ?? "ai",
      reference_date: meta.reference_date ?? "", sources: meta.sources ?? [],
      proposals: meta.proposals ?? [], limitations: [],
    };
    if (last && !last.reply) last.reply = reply; else items.push({ question: "", reply });
  }
  return items;
}

/** Chat state shared by the full chat page and the "Ask BizPilot" drawer. */
export function useChat(chatPath: string, conversations: ConversationSummary[] = []) {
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

  /** Sends one question; resolves when the answer (or an error) is in the thread. */
  async function send(question: string) {
    if (question.length < 2 || loading) return;
    setLoading(true);
    const index = exchanges.length;
    setExchanges(items => [...items, { question }]);
    try {
      const response = await fetch(chatPath, {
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
          : { ...item, reply: payload, fresh: true }));
    } catch {
      setExchanges(items => items.map((item, i) => i === index ? { ...item, error: "Agent unavailable." } : item));
    } finally { setLoading(false); }
  }

  return { exchanges, loading, conversationId, recent, historyError, newChat, openConversation, send };
}

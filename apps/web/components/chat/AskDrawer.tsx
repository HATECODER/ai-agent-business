"use client";

import Link from "next/link";
import { FormEvent, useEffect, useRef, useState, type KeyboardEvent, type RefObject } from "react";
import { ArrowUp, Maximize2, MessageSquarePlus, Sparkles, X } from "lucide-react";

import type { ProposalAction } from "@/lib/agent-types";
import { MAX_MESSAGE_CHARS } from "@/lib/agent-types";
import { ChatMessages } from "./ChatMessages";
import { useChat } from "./useChat";

const SUGGESTIONS = [
  "What needs my attention today?",
  "Kon product er stock kom?",
  "কার কাছে কত টাকা বাকি আছে?",
];

const FOCUSABLE = "a[href], button:not([disabled]), textarea:not([disabled]), input:not([disabled]), [tabindex]:not([tabindex='-1'])";

/**
 * A side panel to ask the Assistant from any page without losing your place. The conversation is
 * saved like any Assistant chat; proposals can be approved here when your role allows it.
 */
export function AskDrawer({ open, onClose, returnFocus }: { open: boolean; onClose: () => void; returnFocus: RefObject<HTMLElement | null> }) {
  const chat = useChat("/api/bff/assistant/chat");
  const [message, setMessage] = useState("");
  const [approvable, setApprovable] = useState<ProposalAction[]>([]);
  const [loadedAccess, setLoadedAccess] = useState(false);
  const panelRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const wasOpen = useRef(false);

  useEffect(() => {
    if (open) {
      wasOpen.current = true;
      window.setTimeout(() => inputRef.current?.focus(), 60);
      if (!loadedAccess) {
        setLoadedAccess(true);
        fetch("/api/bff/proposals", { credentials: "same-origin" })
          .then(response => response.ok ? response.json() as Promise<{ approvable: ProposalAction[] }> : null)
          .then(body => { if (body) setApprovable(body.approvable); })
          .catch(() => undefined);
      }
    } else if (wasOpen.current) {
      wasOpen.current = false;
      returnFocus.current?.focus();
    }
  }, [open, loadedAccess, returnFocus]);

  useEffect(() => {
    if (chat.exchanges.length) endRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [chat.exchanges]);

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key === "Escape") { event.stopPropagation(); onClose(); return; }
    if (event.key !== "Tab" || !panelRef.current) return;
    const items = Array.from(panelRef.current.querySelectorAll<HTMLElement>(FOCUSABLE));
    if (!items.length) return;
    const first = items[0]; const last = items[items.length - 1];
    if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
    else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
  }

  async function send(event: FormEvent) {
    event.preventDefault();
    const question = message.trim();
    if (question.length < 2 || chat.loading) return;
    setMessage("");
    await chat.send(question);
    inputRef.current?.focus();
  }

  return <>
    <div className={`ask-backdrop${open ? " open" : ""}`} aria-hidden="true" onClick={onClose} />
    <div ref={panelRef} className={`ask-drawer${open ? " open" : ""}`} role="dialog" aria-modal="true" aria-labelledby="ask-drawer-title" onKeyDown={onKeyDown}>
      <header className="ask-drawer-head">
        <span className="ask-drawer-icon" aria-hidden="true"><Sparkles size={18} /></span>
        <div>
          <h2 id="ask-drawer-title">Ask BizPilot</h2>
          <p>Answers from your data. Changes wait for approval.</p>
        </div>
        <div className="ask-drawer-tools">
          {chat.exchanges.length > 0 && <button type="button" className="icon-button" aria-label="New chat" title="New chat" onClick={chat.newChat} disabled={chat.loading}><MessageSquarePlus size={17} aria-hidden="true" /></button>}
          <Link className="icon-button" href="/copilot" prefetch={false} aria-label="Open the full Assistant" title="Open the full Assistant" onClick={onClose}><Maximize2 size={16} aria-hidden="true" /></Link>
          <button type="button" className="icon-button" aria-label="Close" onClick={onClose}><X size={18} aria-hidden="true" /></button>
        </div>
      </header>
      <div className="ask-drawer-thread chat-thread" aria-live="polite">
        {chat.exchanges.length === 0 && <div className="ask-drawer-empty">
          <p>Ask in English, বাংলা or Banglish. Try:</p>
          {SUGGESTIONS.map(text => <button key={text} type="button" className="chip" onClick={() => { setMessage(text); inputRef.current?.focus(); }}>{text}</button>)}
        </div>}
        <ChatMessages exchanges={chat.exchanges} approvable={approvable} agentNames={{}} compact />
        <div ref={endRef} />
      </div>
      <form className="chat-compose ask-drawer-compose" onSubmit={send}>
        <label className="sr-only" htmlFor="ask-drawer-message">Question for BizPilot</label>
        <textarea id="ask-drawer-message" ref={inputRef} value={message} maxLength={MAX_MESSAGE_CHARS} rows={1}
          placeholder="Ask anything about your shop…"
          onChange={event => setMessage(event.target.value)}
          onKeyDown={event => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); event.currentTarget.form?.requestSubmit(); } }} />
        <button className="primary-button icon-only" aria-label="Ask" disabled={chat.loading || message.trim().length < 2}><ArrowUp size={18} aria-hidden="true" /></button>
      </form>
    </div>
  </>;
}

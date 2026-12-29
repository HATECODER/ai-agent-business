"use client";

import { MessageCircle, Send } from "lucide-react";
import { FormEvent, useCallback, useEffect, useRef, useState } from "react";

import { readReply } from "@/lib/chat-stream";
import type { CustomerChats } from "@/lib/customer-area";
import { MAX_CHAT_CHARS, mergeLines, type ChatLine, type ChatReply, type MessageList } from "@/lib/widget";

const POLL_MS = 5000;

async function call<T>(path: string, body?: unknown, onText: (text: string) => void = () => {}): Promise<{ status: number; payload: T & { detail?: string } }> {
  try {
    const response = await fetch(path, {
      method: body === undefined ? "GET" : "POST", credentials: "same-origin", cache: "no-store",
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    return await readReply<T>(response, onText);
  } catch {
    return { status: 0, payload: { detail: "No connection. Try again. · আবার চেষ্টা করুন।" } as T & { detail?: string } };
  }
}

/** Chat with one shop from the customer area: the shop's website chat, as this signed-in customer. */
export function CustomerChat({ shopId, shopName }: { shopId: string; shopName: string }) {
  const base = `/api/my/shops/${shopId}/chat`;
  const [history, setHistory] = useState<CustomerChats | null>(null);
  const [lines, setLines] = useState<ChatLine[]>([]);
  const [text, setText] = useState("");
  const [token, setToken] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [waiting, setWaiting] = useState(false);
  const [closed, setClosed] = useState(false);
  const [error, setError] = useState("");
  const [draft, setDraft] = useState(""); // the part of the reply that has arrived so far
  const last = useRef(0);
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    void call<CustomerChats>(base).then(({ status, payload }) => {
      if (status === 200) setHistory(payload); else setError(payload.detail ?? "The chat is unavailable.");
    });
  }, [base]);

  const catchUp = useCallback(async (session: string): Promise<number> => {
    const { status, payload } = await call<Partial<MessageList>>(`${base}/messages`, { token: session, after: last.current });
    if (status === 200 && payload.messages) {
      const fresh = payload.messages;
      last.current = Math.max(last.current, ...fresh.map(message => message.position));
      setLines(list => mergeLines(list, fresh));
      setDraft("");
      setWaiting(payload.waiting === true);
    }
    return status;
  }, [base]);

  // While a person from the shop has the chat, look for their replies.
  useEffect(() => {
    if (!token || !waiting || busy) return;
    const timer = setInterval(() => { if (!document.hidden) void catchUp(token).then(status => { if (status === 404) setWaiting(false); }); }, POLL_MS);
    return () => clearInterval(timer);
  }, [token, waiting, busy, catchUp]);

  useEffect(() => { end.current?.scrollIntoView({ block: "nearest" }); }, [lines, busy, draft]);

  async function start(): Promise<string | null> {
    const { payload } = await call<{ token?: string }>(`${base}/start`, {});
    if (payload.token) { setToken(payload.token); return payload.token; }
    setError(payload.detail ?? "The chat could not start.");
    return null;
  }

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const message = text.trim();
    if (!message || busy) return;
    // The customer's own words show at once; the copy from the server replaces them.
    const dropLocal = () => setLines(list => list.filter(line => line.position !== null));
    setBusy(true); setError(""); setText("");
    setLines(list => [...list, { role: "customer", body: message, position: null }]);
    let sent = false;
    const session = token ?? await start();
    if (session) {
      const { status, payload } = await call<ChatReply>(`${base}/message`, { token: session, message }, setDraft);
      if (status === 404 || (status === 200 && payload.status === "expired")) {
        setToken(null); setWaiting(false); setLines([]); last.current = 0;
        setError("This chat ended. Send your message again. · আবার লিখুন।");
      } else if (status === 200) {
        sent = true;
        setWaiting(payload.waiting);
        const read = payload.status === "closed" ? 0 : await catchUp(session);
        if (read !== 200) {
          if (payload.status !== "waiting") setLines(list => [...list, { role: "agent" as const, body: payload.reply, position: null }]);
        }
        if (payload.status === "closed") setClosed(true);
      } else {
        setError(payload.detail ?? "The message was not sent. Try again.");
        // The connection may have dropped after the message was stored.
        const before = last.current;
        if (status === 0 && await catchUp(session) === 200 && last.current > before) sent = true;
      }
    }
    if (!sent) { dropLocal(); setText(now => now || message); }
    setDraft(""); setBusy(false);
  }

  if (history && !history.available && history.messages.length === 0) return null; // the shop has no chat
  const speaker = (role: ChatLine["role"]) => role === "customer" ? "user" : "agent";
  return <section className="panel pay-card customer-chat" aria-labelledby="my-chat">
    <h2 id="my-chat"><MessageCircle size={18} aria-hidden="true" />Chat with {shopName}</h2>
    <p className="answer-meta">An AI assistant answers from the shop&rsquo;s own records, including your orders. A person from the shop can take over.</p>
    <div className="widget-thread customer-thread" role="log" aria-live="polite" aria-label="Chat messages" tabIndex={0}>
      {history?.messages.map((line, index) => <p key={`h${index}`} className={`bubble ${speaker(line.role)} earlier`}>
        {line.role === "owner" && <strong className="widget-person">{shopName}</strong>}{line.body}
      </p>)}
      {history && history.messages.length > 0 && lines.length === 0 && <p className="widget-waiting">Earlier messages · আগের কথা</p>}
      {lines.map((line, index) => <p key={index} className={`bubble ${speaker(line.role)}`}>
        {line.role === "owner" && <strong className="widget-person">{shopName}</strong>}{line.body}
      </p>)}
      {/* Screen readers get the finished reply once, not every word. */}
      {busy && (draft ? <p className="bubble agent" aria-hidden="true">{draft}</p> : <p className="bubble agent pending">Writing… · লিখছে…</p>)}
      {waiting && !busy && <p className="widget-waiting">A person will reply here soon. · একজন মানুষ শিগগির উত্তর দেবেন।</p>}
      <div ref={end} />
    </div>
    {error && <p className="notice error" role="alert">{error}</p>}
    {history?.available && !closed && <form className="widget-compose" onSubmit={send}>
      <label className="sr-only" htmlFor="my-chat-text">Your message</label>
      <textarea id="my-chat-text" rows={1} value={text} maxLength={MAX_CHAT_CHARS} placeholder="Write here · এখানে লিখুন" onChange={event => setText(event.target.value)}
        onKeyDown={event => { if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); event.currentTarget.form?.requestSubmit(); } }} />
      <button type="submit" className="primary-button" disabled={busy || !text.trim()} aria-label="Send message"><Send size={16} aria-hidden="true" /></button>
    </form>}
    {history && !history.available && <p className="answer-meta">The shop&rsquo;s chat is switched off right now. Contact the shop directly.</p>}
    <p className="widget-note">Please don&rsquo;t share passwords, PINs or OTPs. · পাসওয়ার্ড, PIN বা OTP লিখবেন না।</p>
  </section>;
}

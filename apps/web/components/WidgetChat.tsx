"use client";

import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { MessageCircle, Send } from "lucide-react";

import { readReply } from "@/lib/chat-stream";
import { MAX_CHAT_CHARS, TURNSTILE_ORIGIN, hostOrigin, mergeLines, type ChatLine, type ChatReply, type MessageList, type WidgetConfig } from "@/lib/widget";

interface Turnstile { render: (element: HTMLElement, options: Record<string, unknown>) => string; reset: (id: string) => void; }

const POLL_MS = 5000;

async function call<T>(action: string, body: unknown, onText: (text: string) => void = () => {}): Promise<{ status: number; payload: T & { detail?: string } }> {
  try {
    const response = await fetch(`/api/widget/${action}`, {
      method: "POST", credentials: "omit", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    return await readReply<T>(response, onText);
  } catch {
    return { status: 0, payload: { detail: "No connection. Try again. · আবার চেষ্টা করুন।" } as T & { detail?: string } };
  }
}

/** Storage can be blocked inside a frame; the chat then simply starts fresh on each page. */
const store = {
  read: (key: string) => { try { return sessionStorage.getItem(key); } catch { return null; } },
  write: (key: string, value: string | null) => { try { if (value) sessionStorage.setItem(key, value); else sessionStorage.removeItem(key); } catch { /* not kept */ } },
};

/** The visitor's side of the shop's chat. Every message is plain text in both directions. */
export function WidgetChat({ widgetKey, config, siteKey, passedOrigin }: { widgetKey: string; config: WidgetConfig; siteKey: string; passedOrigin: string | null }) {
  const [lines, setLines] = useState<ChatLine[]>([]);
  const [text, setText] = useState("");
  const [human, setHuman] = useState("");
  const [token, setToken] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [closed, setClosed] = useState(false);
  const [waiting, setWaiting] = useState(false); // a person has this chat
  const [error, setError] = useState("");
  const check = useRef<HTMLDivElement>(null);
  const checkId = useRef<string | null>(null);
  const end = useRef<HTMLDivElement>(null);
  const [draft, setDraft] = useState(""); // the part of the reply that has arrived so far
  const last = useRef(0); // the newest message read from the server
  const storageKey = `bp_chat_${widgetKey}`;

  const keep = useCallback((value: string | null) => { setToken(value); store.write(storageKey, value); }, [storageKey]);

  /** Read messages newer than the last one shown. Returns the response status. */
  const catchUp = useCallback(async (session: string): Promise<number> => {
    const { status, payload } = await call<Partial<MessageList>>("messages", { token: session, after: last.current });
    if (status === 200 && payload.messages) {
      const fresh = payload.messages;
      last.current = Math.max(last.current, ...fresh.map(message => message.position));
      setLines(list => mergeLines(list, fresh));
      setDraft("");
      setWaiting(payload.waiting === true);
    }
    return status;
  }, []);

  // Pick an earlier chat up again when the visitor moves to another page of the shop.
  useEffect(() => {
    const earlier = store.read(storageKey);
    if (!earlier) return;
    void catchUp(earlier).then(status => {
      if (status === 200) setToken(earlier);
      else if (status === 404) store.write(storageKey, null);
    });
  }, [storageKey, catchUp]);

  // While a person has the chat, look for their replies.
  useEffect(() => {
    if (!token || !waiting || busy) return;
    const timer = setInterval(() => { if (!document.hidden) void catchUp(token).then(status => { if (status === 404) setWaiting(false); }); }, POLL_MS);
    return () => clearInterval(timer);
  }, [token, waiting, busy, catchUp]);

  // The visitor check, only until a session exists.
  useEffect(() => {
    if (token) return;
    const render = () => {
      const turnstile = (window as unknown as { turnstile?: Turnstile }).turnstile;
      if (turnstile && check.current && !check.current.hasChildNodes()) {
        checkId.current = turnstile.render(check.current, { sitekey: siteKey, size: "flexible", callback: setHuman, "expired-callback": () => setHuman("") });
      }
    };
    if ((window as unknown as { turnstile?: Turnstile }).turnstile) { render(); return; }
    const script = document.createElement("script");
    script.src = `${TURNSTILE_ORIGIN}/turnstile/v0/api.js?render=explicit`;
    script.async = true;
    script.onload = render;
    script.onerror = () => setError("The visitor check could not load. Reload the page. · পেজটি আবার লোড করুন।");
    document.head.appendChild(script);
  }, [token, siteKey]);

  useEffect(() => { end.current?.scrollIntoView({ block: "nearest" }); }, [lines, busy, draft]);

  async function openSession(): Promise<string | null> {
    // Opened as a page of its own (the shop's chat link), the chat is on BizPilot itself.
    const alone = window.top === window;
    const ancestor = alone ? location.origin : (location as unknown as { ancestorOrigins?: DOMStringList }).ancestorOrigins?.[0];
    const { payload } = await call<{ token?: string }>("session", { key: widgetKey, origin: hostOrigin(ancestor, passedOrigin), turnstile_token: human });
    if (payload.token) { keep(payload.token); return payload.token; }
    setError(payload.detail ?? "The chat could not start.");
    // A visitor check works once, so ask for a new one before the next try.
    setHuman("");
    if (checkId.current) (window as unknown as { turnstile?: Turnstile }).turnstile?.reset(checkId.current);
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
    const session = token ?? await openSession();
    if (session) {
      const { status, payload } = await call<ChatReply>("message", { token: session, message }, setDraft);
      if (status === 200 && payload.status === "expired") {
        keep(null); setHuman(""); setLines([]); setWaiting(false); last.current = 0;
        setError("This chat ended. Send your message again. · আবার লিখুন।");
      } else if (status === 200) {
        sent = true;
        setWaiting(payload.waiting);
        // The server keeps the order when a person writes at the same moment. A closed chat stores nothing.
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

  const greeting = [config.greeting_bn, config.greeting_en].filter(Boolean).join("\n") || "আসসালামু আলাইকুম! কী খুঁজছেন?\nHello! What are you looking for?";
  return <main className="widget-page">
    <header className="widget-head">
      <h1>{config.shop_name}</h1>
      <p>Answers from an AI assistant · AI সহকারী উত্তর দেয়</p>
    </header>
    <div className="widget-thread" role="log" aria-live="polite" aria-label="Chat messages" tabIndex={0}>
      <p className="bubble agent">{greeting}</p>
      {lines.map((line, index) => <p key={index} className={`bubble ${line.role === "customer" ? "user" : "agent"}`}>
        {line.role === "owner" && <strong className="widget-person">{config.shop_name}</strong>}{line.body}
      </p>)}
      {/* Screen readers get the finished reply once, not every word. */}
      {busy && (draft ? <p className="bubble agent" aria-hidden="true">{draft}</p> : <p className="bubble agent pending">Writing… · লিখছে…</p>)}
      {waiting && !busy && <p className="widget-waiting">A person will reply here soon. · একজন মানুষ শিগগির উত্তর দেবেন।</p>}
      <div ref={end} />
    </div>
    {error && <p className="widget-error" role="alert">{error}</p>}
    {closed && config.whatsapp && <a className="primary-button" href={`https://wa.me/${config.whatsapp}`} target="_blank" rel="noopener noreferrer"><MessageCircle size={16} aria-hidden="true" />WhatsApp</a>}
    {!token && <div ref={check} className="widget-check" />}
    {!closed && <form className="widget-compose" onSubmit={send}>
      <label className="sr-only" htmlFor="widget-text">Your message</label>
      <textarea id="widget-text" rows={1} value={text} maxLength={MAX_CHAT_CHARS} placeholder="Write here · এখানে লিখুন" onChange={event => setText(event.target.value)}
        onKeyDown={event => { if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); event.currentTarget.form?.requestSubmit(); } }} />
      <button type="submit" className="primary-button" disabled={busy || !text.trim() || (!token && !human)} aria-label="Send message"><Send size={16} aria-hidden="true" /></button>
    </form>}
    <p className="widget-note">Please don&rsquo;t share passwords, PINs or OTPs. · পাসওয়ার্ড, PIN বা OTP লিখবেন না।</p>
  </main>;
}

"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { CheckCheck, FileCheck2, Inbox, Send, UserCheck } from "lucide-react";

import { REASON_NAMES, type TicketDetail } from "@/lib/inbox";
import { STATUS_NAMES, phoneText } from "@/lib/leads";
import { detail as errorText, send } from "@/lib/send";
import { accountFor } from "@/lib/ui-prefs";
import { TicketChip } from "./InboxBoard";
import { BandChip } from "./LeadsBoard";
import { AppShell } from "./shell/AppShell";
import { INBOX_CHANGED } from "./shell/usePendingCount";
import { Timeline } from "./Timeline";
import { StateNotice } from "./ui/Notice";
import { PageHeader } from "./ui/PageHeader";
import { useToast } from "./ui/Toast";

const REFRESH_MS = 10_000;
const SPEAKER = { customer: "Visitor", agent: "AI", owner: "Your shop" };
const when = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Dhaka", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

interface Props {
  workspaceName: string;
  roleLabel: string;
  state: "configuration" | "signed_out" | "denied" | "unavailable" | "not_found" | "ready";
  detail: TicketDetail | null;
  permissions: string[];
}

/** One website chat: the conversation, the reply box, and the lead it belongs to. */
export function TicketSheet({ workspaceName, roleLabel, state, detail, permissions }: Props) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const router = useRouter();
  const toast = useToast();
  const end = useRef<HTMLDivElement>(null);
  const ticket = detail?.ticket;
  const lead = detail?.lead;
  const live = !!ticket && ticket.status !== "resolved";
  const canReply = live && permissions.includes("inbox.reply");
  const last = detail?.messages.at(-1)?.position;

  // New messages from the visitor appear without a reload while the page is in view.
  useEffect(() => {
    if (!live) return;
    const timer = setInterval(() => { if (!document.hidden) router.refresh(); }, REFRESH_MS);
    return () => clearInterval(timer);
  }, [live, router]);
  useEffect(() => { end.current?.scrollIntoView({ block: "nearest" }); }, [last]);

  async function act(action: "reply" | "assign" | "resolve", done: string, body?: unknown): Promise<void> {
    if (!ticket || busy) return;
    setBusy(true); setError("");
    const result = await send(`/api/bff/inbox/${ticket.ticket_key}/${action}`, "POST", body);
    setBusy(false);
    if (!result.ok) { setError(errorText(result.payload, "That did not work. Try again.")); return; }
    if (action === "reply") setText("");
    toast({ title: done });
    window.dispatchEvent(new Event(INBOX_CHANGED));
    router.refresh();
  }

  function reply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (text.trim()) void act("reply", "Shown in the visitor's chat", { message: text.trim() });
  }

  return <AppShell active="inbox" workspaceName={workspaceName} roleLabel={roleLabel} account={accountFor(state)}>
    <PageHeader icon={Inbox} eyebrow={ticket?.ticket_key ?? "Chat"} title={ticket?.customer_name ?? "Website visitor"} back={{ href: "/inbox", label: "Inbox" }}
      description={ticket ? REASON_NAMES[ticket.reason] : undefined}
      actions={ticket && canReply && <>
        {!ticket.assigned_to_you && <button type="button" className="secondary-button" disabled={busy} onClick={() => void act("assign", "This chat is yours")}><UserCheck size={16} aria-hidden="true" />Assign to me</button>}
        <button type="button" className="secondary-button" disabled={busy} onClick={() => void act("resolve", "Resolved. The AI answers this chat again")}><CheckCheck size={16} aria-hidden="true" />Resolve</button>
      </>} />
    <StateNotice state={state} subject="this chat" title="Chat" denied="Your role cannot see the inbox." />
    {detail && ticket && <>
      <div className="lead-columns">
        <section className="panel purchase-section" aria-labelledby="chat-title">
          <h2 id="chat-title">Conversation <TicketChip ticket={ticket} /></h2>
          <div className="ticket-thread" role="log" aria-label="Messages" tabIndex={0}>
            {detail.messages.map(message => <p key={message.position} className={`bubble ${message.role === "customer" ? "agent" : "user"}`}>
              <small>{SPEAKER[message.role]} · {when.format(new Date(message.created_at))}</small>{message.body}
            </p>)}
            <div ref={end} />
          </div>
          {error && <p className="proposal-error" role="alert">{error}</p>}
          {canReply && !ticket.chat_ended && <form className="ticket-reply" onSubmit={reply}>
            <label className="sr-only" htmlFor="ticket-text">Your reply</label>
            <textarea id="ticket-text" rows={3} required maxLength={1000} value={text} onChange={event => setText(event.target.value)} placeholder="Write to the visitor · এখানে উত্তর লিখুন" />
            <button type="submit" className="primary-button" disabled={busy || !text.trim()}><Send size={16} aria-hidden="true" />Reply</button>
          </form>}
          <p className="muted-small">{!live ? "Resolved. The AI answers this visitor again."
            : ticket.chat_ended ? "The visitor's chat has ended, so they cannot see a reply. Call them if they left a number."
            : "The AI is silent in this chat. The visitor sees your reply while their chat is open."}</p>
        </section>
        <section className="panel purchase-section" aria-labelledby="chat-lead">
          <h2 id="chat-lead">Lead {lead && <BandChip lead={lead} />}</h2>
          {lead ? <>
            <dl className="fact-list">
              <div><dt>Name</dt><dd><a href={`/leads/${lead.lead_key}`}>{lead.name}</a></dd></div>
              <div><dt>Phone</dt><dd>{phoneText(lead)}</dd></div>
              {ticket?.verified_customer && <p className="notice success unverified-note" role="note">This customer is signed in to their BizPilot customer account, so this chat is really theirs.</p>}
              {ticket?.phone_unverified && <p className="notice warning unverified-note" role="note">Matched only by the phone number the visitor typed. It may not be this customer: check before sharing order or payment details.</p>}
              <div><dt>Status</dt><dd>{STATUS_NAMES[lead.status]}</dd></div>
              <div><dt>Interested in</dt><dd>{lead.interest || "Not noted"}</dd></div>
            </dl>
            {permissions.includes("leads.log") && lead.status !== "won" && lead.status !== "lost" && <div className="page-actions"><a className="primary-button" href={`/quotations/new?lead=${lead.lead_key}`}><FileCheck2 size={16} aria-hidden="true" />Create quotation</a></div>}
          </> : <p className="muted-small">This visitor has not left a name or number.</p>}
        </section>
      </div>
      {lead && <Timeline page={detail.timeline} href={`/leads/${lead.lead_key}`} older={false} />}
    </>}
  </AppShell>;
}

import { Inbox, MessageSquareText } from "lucide-react";

import { REASON_NAMES, minutesText, ticketState, type InboxView, type Ticket } from "@/lib/inbox";
import { accountFor } from "@/lib/ui-prefs";
import { AppShell } from "./shell/AppShell";
import { EmptyState } from "./ui/EmptyState";
import { StateNotice } from "./ui/Notice";
import { PageHeader } from "./ui/PageHeader";

interface Props {
  workspaceName: string;
  roleLabel: string;
  state: "configuration" | "signed_out" | "denied" | "unavailable" | "not_found" | "ready";
  view: InboxView | null;
}

/** The chip for a ticket: how long the visitor has waited, or that nothing is needed. */
export function TicketChip({ ticket }: { ticket: Ticket }) {
  return <span className={`status-pill ${ticket.status === "resolved" ? "" : ticket.needs_reply ? "band-warm" : "band-cold"}`}>{ticketState(ticket)}</span>;
}

/** Website chats a person must answer, those waiting for a reply first. */
export function InboxBoard({ workspaceName, roleLabel, state, view }: Props) {
  return <AppShell active="inbox" workspaceName={workspaceName} roleLabel={roleLabel} account={accountFor(state)}>
    <PageHeader icon={Inbox} eyebrow="Revenue" title="Inbox"
      description="Website chats that need a person. The AI stays silent in a chat until you mark it resolved." />
    <StateNotice state={state} subject="the inbox" title="Inbox" denied="Your role cannot see the inbox." />
    {view && <>
      <p className="muted-small">{view.open_count} waiting or in progress{view.median_first_reply_minutes === null ? "" : ` · Usual first reply over the last 30 days: ${minutesText(view.median_first_reply_minutes)}`}</p>
      {view.tickets.length === 0
        ? <div className="panel"><EmptyState icon={MessageSquareText} title="No chats need you">When a visitor asks for a discount, has a complaint or wants a person, the chat appears here.</EmptyState></div>
        : <section className="panel purchase-section" aria-label="Chats"><ul className="row-list">{view.tickets.map(ticket => <li key={ticket.ticket_key}>
            <a href={`/inbox/${ticket.ticket_key}`}>
              <span className="row-main"><strong>{ticket.customer_name ?? "Website visitor"}{ticket.verified_customer ? <span className="verified-tag">Signed-in customer</span> : ticket.phone_unverified && <span className="unverified-tag">Phone not verified</span>}</strong><small>{REASON_NAMES[ticket.reason]} · {ticket.assigned_to_you ? "Yours" : ticket.assigned_to ? `With ${ticket.assigned_to}` : ticket.status === "resolved" ? "Closed" : "Nobody has it yet"}</small></span>
              <TicketChip ticket={ticket} />
            </a>
          </li>)}</ul></section>}
    </>}
  </AppShell>;
}

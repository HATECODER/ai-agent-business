"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { CalendarX2, Inbox, MessageCircle, PhoneCall, UserRoundCheck } from "lucide-react";

import type { AgentProposal } from "@/lib/agent-types";
import { PRIORITY_NAMES, followUpHref, type NextAction, type NextActionList } from "@/lib/follow-ups";
import { detail as errorText, send } from "@/lib/send";
import { ProposalCard } from "./ProposalCard";
import { EmptyState } from "./ui/EmptyState";
import { useToast } from "./ui/Toast";

/** Who to contact today, most urgent first. You send every message yourself. */
export function FollowUps({ list, canLog, canApproveDraft }: { list: NextActionList; canLog: boolean; canApproveDraft: boolean }) {
  const [done, setDone] = useState<string[]>([]);
  const actions = list.actions.filter(action => !done.includes(action.subject_key));
  if (actions.length === 0) return <EmptyState icon={UserRoundCheck} title="Nobody is waiting for you">Quotations without an answer, planned follow-ups and quiet hot leads appear here.</EmptyState>;
  return <>
    <ul className="follow-ups">{actions.map(action => <FollowUp key={action.subject_key} action={action} canLog={canLog} canApproveDraft={canApproveDraft} onDone={() => setDone(keys => [...keys, action.subject_key])} />)}</ul>
    {list.hidden > 0 && <p className="muted-small">+{list.hidden} more after these</p>}
  </>;
}

function FollowUp({ action, canLog, canApproveDraft, onDone }: { action: NextAction; canLog: boolean; canApproveDraft: boolean; onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [proposal, setProposal] = useState<AgentProposal | null>(null);
  const router = useRouter();
  const toast = useToast();
  const href = followUpHref(action);

  async function run(path: string, body?: unknown): Promise<Record<string, unknown> | null> {
    setBusy(true); setError("");
    const result = await send(path, "POST", body);
    setBusy(false);
    if (!result.ok) { setError(errorText(result.payload, "That did not work. Try again.")); return null; }
    return result.payload;
  }
  async function draft() {
    const made = await run(`/api/bff/next-actions/${action.subject_key}/draft`);
    if (made) setProposal(made as unknown as AgentProposal);
  }
  async function finish(path: string, title: string, body?: unknown) {
    if (!await run(path, body)) return;
    toast({ title });
    onDone();
    router.refresh();
  }

  return <li>
    <div className="follow-up-head">
      <span className="row-main"><strong>{href ? <a href={href}>{action.name}</a> : action.name}</strong><small>{action.reason}</small></span>
      <span className={`status-pill ${action.priority === 1 ? "band-hot" : action.priority === 2 ? "band-warm" : "band-cold"}`}>{PRIORITY_NAMES[action.priority]}</span>
    </div>
    {error && <p className="proposal-error" role="alert">{error}</p>}
    {proposal && <ProposalCard initial={proposal} canApprove={canApproveDraft} />}
    {canLog && <div className="page-actions">
      {action.ticket_key
        ? <a className="secondary-button small" href={`/inbox/${action.ticket_key}`}><Inbox size={14} aria-hidden="true" />Reply in Inbox</a>
        : action.drafted_today
          ? <a className="secondary-button small" href="/drafts"><MessageCircle size={14} aria-hidden="true" />Drafted today</a>
          : !proposal && <button type="button" className="secondary-button small" disabled={busy} onClick={() => void draft()}><MessageCircle size={14} aria-hidden="true" />Draft message</button>}
      {action.lead_key && !action.ticket_key && <button type="button" className="secondary-button small" disabled={busy}
        onClick={() => void finish(`/api/bff/leads/${action.lead_key}/contact`, "Saved to the lead's timeline", { kind: "message", note: "Contacted from the follow-up list" })}><PhoneCall size={14} aria-hidden="true" />Mark contacted</button>}
      <button type="button" className="ghost-button small" disabled={busy} onClick={() => void finish(`/api/bff/next-actions/${action.subject_key}/dismiss`, "Put off for 3 days")}><CalendarX2 size={14} aria-hidden="true" />Not today</button>
    </div>}
  </li>;
}

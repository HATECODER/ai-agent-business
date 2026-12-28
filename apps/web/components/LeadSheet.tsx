"use client";

import { FormEvent, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Bot, FileCheck2, Target } from "lucide-react";

import type { AgentProposal } from "@/lib/agent-types";
import { taka } from "@/lib/dashboard";
import { CONTACT_KINDS, CONTACT_NAMES, LEAD_STATUSES, SOURCE_NAMES, STATUS_NAMES, phoneText, type Lead, type LeadDetail } from "@/lib/leads";
import { detail as errorText, send } from "@/lib/send";
import { accountFor } from "@/lib/ui-prefs";
import { PortalAccessPanel } from "./customer/PortalAccessPanel";
import { BandChip } from "./LeadsBoard";
import { PROPOSAL_DECIDED, ProposalCard } from "./ProposalCard";
import { AppShell } from "./shell/AppShell";
import { Timeline } from "./Timeline";
import { StateNotice } from "./ui/Notice";
import { PageHeader } from "./ui/PageHeader";
import { useToast } from "./ui/Toast";

interface Props {
  workspaceName: string;
  roleLabel: string;
  state: "configuration" | "signed_out" | "denied" | "unavailable" | "not_found" | "ready";
  detail: LeadDetail | null;
  permissions: string[];
  older: boolean;
}

/** One lead: details, why it scored what it did, contact notes, changes and history. */
export function LeadSheet({ workspaceName, roleLabel, state, detail, permissions, older }: Props) {
  const router = useRouter();
  useEffect(() => {
    const refresh = () => router.refresh(); // an approved change shows without a reload
    window.addEventListener(PROPOSAL_DECIDED, refresh);
    return () => window.removeEventListener(PROPOSAL_DECIDED, refresh);
  }, [router]);
  const lead = detail?.lead;
  return <AppShell active="leads" workspaceName={workspaceName} roleLabel={roleLabel} account={accountFor(state)}>
    <PageHeader icon={Target} eyebrow={lead?.lead_key ?? "Lead"} title={lead?.name ?? "Lead"} back={{ href: "/leads", label: "Leads" }}
      description={lead?.interest || undefined}
      actions={lead && <>
        {permissions.includes("leads.log") && lead.status !== "won" && lead.status !== "lost" && <a className="primary-button" href={`/quotations/new?lead=${lead.lead_key}`}><FileCheck2 size={16} aria-hidden="true" />Create quotation</a>}
        <a className="secondary-button" href="/agents/lead_manager"><Bot size={16} aria-hidden="true" />Ask Lead agent</a>
      </>} />
    <StateNotice state={state} subject="this lead" title="Lead" denied="Your role cannot see leads." />
    {detail && lead && <>
      <div className="lead-columns">
        <section className="panel purchase-section" aria-labelledby="lead-about">
          <h2 id="lead-about">Details</h2>
          <dl className="fact-list">
            <div><dt>Status</dt><dd>{STATUS_NAMES[lead.status]}{lead.lost_reason ? `: ${lead.lost_reason}` : ""}</dd></div>
            <div><dt>Phone</dt><dd>{phoneText(lead)}</dd></div>
            <div><dt>Source</dt><dd>{SOURCE_NAMES[lead.source]}</dd></div>
            <div><dt>Expected value</dt><dd>{lead.expected_value_bdt === null ? "Not set" : taka(lead.expected_value_bdt)}</dd></div>
            <div><dt>Last contact</dt><dd>{lead.last_contact_on ?? "Never"}</dd></div>
            <div><dt>Follow up</dt><dd>{lead.next_follow_up_on ?? "Not set"}</dd></div>
            <div><dt>Assigned to</dt><dd>{lead.assigned_to_you ? "You" : lead.assigned_to ?? "Nobody"}</dd></div>
            {lead.customer_key && <div><dt>Customer</dt><dd>{permissions.includes("customers.detail.read") ? <a href={`/customers/${lead.customer_key}`}>{lead.customer_key}</a> : lead.customer_key}</dd></div>}
          </dl>
        </section>
        <section className="panel purchase-section" aria-labelledby="lead-score">
          <h2 id="lead-score">Why this score <BandChip lead={lead} /></h2>
          <ul className="score-list">
            {lead.reasons.map(reason => <li key={reason.rule} className={reason.applied ? "applied" : undefined}>
              <span>{reason.label}</span>
              <strong>{reason.applied ? `${reason.points > 0 ? "+" : ""}${reason.points}` : "0"}</strong>
            </li>)}
          </ul>
          <p className="muted-small">Fixed rules on your shop&rsquo;s data, kept between 0 and 100. No AI guess is involved.</p>
        </section>
      </div>
      {permissions.includes("leads.log") && <div className="lead-columns">
        <LogContact leadKey={lead.lead_key} />
        <ChangeLead key={lead.record_version} lead={lead} canApprove={permissions.includes("leads.manage")} />
      </div>}
      {permissions.includes("leads.read") && <PortalAccessPanel target={{ lead_key: lead.lead_key }} canManage={permissions.includes("leads.manage")} />}
      <Timeline page={detail.timeline} href={`/leads/${lead.lead_key}`} older={older} />
    </>}
  </AppShell>;
}

function LogContact({ leadKey }: { leadKey: string }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const router = useRouter();
  const toast = useToast();

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    setBusy(true); setError("");
    const result = await send(`/api/bff/leads/${leadKey}/contact`, "POST", Object.fromEntries(new FormData(form)));
    setBusy(false);
    if (!result.ok) { setError(errorText(result.payload, "The note was not saved.")); return; }
    form.reset();
    toast({ title: "Saved to the timeline" });
    router.refresh();
  }

  return <form className="panel profile-form" onSubmit={save} aria-label="Record contact">
    <h2>Record contact</h2>
    <label>What happened<select name="kind" defaultValue="call">{CONTACT_KINDS.map(kind => <option key={kind} value={kind}>{CONTACT_NAMES[kind]}</option>)}</select></label>
    <label>Note<textarea name="note" required minLength={2} maxLength={300} rows={2} placeholder="Wants 3 pieces, will confirm tomorrow" /></label>
    {error && <p className="proposal-error" role="alert">{error}</p>}
    <div className="page-actions"><button type="submit" className="secondary-button" disabled={busy}>Save to timeline</button></div>
  </form>;
}

function ChangeLead({ lead, canApprove }: { lead: Lead; canApprove: boolean }) {
  const [status, setStatus] = useState(lead.status);
  const [followUp, setFollowUp] = useState(lead.next_follow_up_on ?? "");
  const [reason, setReason] = useState("");
  const [mine, setMine] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [proposal, setProposal] = useState<AgentProposal | null>(null);
  const closed = status === "won" || status === "lost";

  async function ask(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true); setError("");
    const result = await send(`/api/bff/leads/${lead.lead_key}/propose-update`, "POST", {
      record_version: lead.record_version, status: status === lead.status ? null : status,
      next_follow_up_on: !closed && followUp && followUp !== lead.next_follow_up_on ? followUp : null,
      assign_to_me: mine, lost_reason: status === "lost" ? reason : "",
    });
    setBusy(false);
    if (!result.ok) { setError(errorText(result.payload, "The change was not saved.")); return; }
    setProposal(result.payload as unknown as AgentProposal);
  }

  if (proposal) return <ProposalCard initial={proposal} canApprove={canApprove} />;
  return <form className="panel profile-form" onSubmit={ask} aria-label="Change this lead">
    <h2>Change this lead</h2>
    <label>Status<select value={status} onChange={event => setStatus(event.target.value as Lead["status"])}>{LEAD_STATUSES.map(s => <option key={s} value={s}>{STATUS_NAMES[s]}</option>)}</select></label>
    {status === "lost" && lead.status !== "lost" && <label>Why was it lost?<input type="text" required maxLength={200} value={reason} onChange={event => setReason(event.target.value)} /></label>}
    {!closed && <label>Next follow-up<input type="date" value={followUp} onChange={event => setFollowUp(event.target.value)} /></label>}
    {!lead.assigned_to_you && <label className="checkbox-label"><input type="checkbox" checked={mine} onChange={event => setMine(event.target.checked)} />Assign to me</label>}
    {error && <p className="proposal-error" role="alert">{error}</p>}
    <div className="page-actions"><button type="submit" className="primary-button" disabled={busy}>Review change</button></div>
  </form>;
}

import { Clock, Hourglass, ShieldCheck, Users } from "lucide-react";

import type { AgentProposal, ProposalAction } from "@/lib/agent-types";
import { byAgent, expiryLabel } from "@/lib/approvals";
import { accountFor } from "@/lib/ui-prefs";
import { agentIcon, agentLabel } from "./agents/agentIcons";
import { ProposalCard } from "./ProposalCard";
import { AppShell } from "./shell/AppShell";
import { EmptyState, MetricCard } from "./ui/EmptyState";
import { Notice, StateNotice } from "./ui/Notice";
import { PageHeader } from "./ui/PageHeader";

interface Props {
  workspaceName: string;
  roleLabel: string;
  state: "configuration" | "signed_out" | "denied" | "unavailable" | "ready";
  proposals: AgentProposal[];
  visible: boolean;
  approvable: ProposalAction[];
  now: string;
}

/** Every change an agent wants to make, in one place. Nothing happens until someone approves. */
export function ApprovalsBoard({ workspaceName, roleLabel, state, proposals, visible, approvable, now }: Props) {
  const groups = byAgent(proposals);
  const mine = proposals.filter(item => approvable.includes(item.action_type)).length;
  const reference = new Date(now);
  return <AppShell active="approvals" workspaceName={workspaceName} roleLabel={roleLabel} account={accountFor(state)}>
    <PageHeader icon={ShieldCheck} eyebrow="Human in the loop" title="Approvals"
      description="Agents only propose changes. Each one waits here until a member with the right permission approves or rejects it." />
    <StateNotice state={state} subject="approvals" title="Approvals" denied="Your account does not have access to this workspace." />
    {state === "ready" && !visible && <Notice tone="info" title="Not part of your role">Your role cannot see proposals in this workspace. Ask an owner or manager.</Notice>}
    {state === "ready" && visible && <>
      <section className="metric-grid" aria-label="Approvals summary">
        <MetricCard label="Waiting" value={proposals.length} icon={Hourglass} tone={proposals.length ? "warning" : "brand"} hint={proposals.length ? "Oldest first" : "All caught up"} />
        <MetricCard label="You can decide" value={mine} icon={ShieldCheck} tone="brand" hint={mine < proposals.length ? "Others need a different role" : undefined} />
        <MetricCard label="Agents asking" value={groups.length} icon={Users} />
      </section>
      {proposals.length === 0
        ? <div className="panel"><EmptyState icon={ShieldCheck} title="All caught up" action={<a className="secondary-button" href="/copilot">Ask the Assistant</a>}>Nothing is waiting. When an agent suggests a task, a stock change or a payment record, it appears here first.</EmptyState></div>
        : groups.map(group => {
            const Icon = agentIcon(group.agentId);
            return <section key={group.agentId} className="approval-group" aria-labelledby={`approvals-${group.agentId}`}>
              <h2 id={`approvals-${group.agentId}`}><span className="dash-card-icon" aria-hidden="true"><Icon size={16} /></span>{agentLabel(group.agentId)}<span className="count-pill">{group.items.length}</span></h2>
              <div className="approval-list">
                {group.items.map(item => <div key={item.id} className="approval-item">
                  <ProposalCard initial={item} canApprove={approvable.includes(item.action_type)} />
                  <p className="approval-meta"><Clock size={13} aria-hidden="true" />Asked {new Date(item.created_at).toLocaleString("en-GB", { timeZone: "Asia/Dhaka", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}{expiryLabel(item.expires_at, reference) && <> · {expiryLabel(item.expires_at, reference)}</>}</p>
                </div>)}
              </div>
            </section>;
          })}
      <p className="muted-small approvals-footnote">Decided items leave this list. Approved changes show up where they belong (Inventory, Invoices, Drafts and so on), and each one is recorded in <a href="/audit">Activity</a>.</p>
    </>}
  </AppShell>;
}

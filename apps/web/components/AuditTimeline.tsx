import { History } from "lucide-react";

import { auditActor, auditLabel, type AuditPage } from "@/lib/audit";
import { accountFor } from "@/lib/ui-prefs";
import { agentLabel } from "./agents/agentIcons";
import { AppShell } from "./shell/AppShell";
import { EmptyState } from "./ui/EmptyState";
import { Notice, StateNotice } from "./ui/Notice";
import { PageHeader } from "./ui/PageHeader";

interface Props {
  workspaceName: string;
  roleLabel: string;
  state: "configuration" | "signed_out" | "denied" | "unavailable" | "ready";
  /** Null when the member's role cannot see activity. */
  page: AuditPage | null;
  older: boolean;
}

const when = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Dhaka", day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });

/** Who did what, newest first. Entries are written by the API and can never be edited or removed here. */
export function AuditTimeline({ workspaceName, roleLabel, state, page, older }: Props) {
  return <AppShell active="audit" workspaceName={workspaceName} roleLabel={roleLabel} account={accountFor(state)}>
    <PageHeader icon={History} eyebrow="Audit log" title="Activity"
      description="Every request, decision and settings change, newest first. Operations and Growth members see their own area only." />
    <StateNotice state={state} subject="activity" title="Activity" denied="Your account does not have access to this workspace." />
    {state === "ready" && !page && <Notice tone="info" title="Not part of your role">Your role cannot see activity in this workspace. Ask an owner or manager.</Notice>}
    {page && <section className="panel" aria-label="Activity list">
      {page.events.length === 0
        ? <EmptyState icon={History} title={older ? "Nothing older" : "No activity yet"}>{older ? "You have reached the start of the log." : "Approvals and settings changes appear here."}</EmptyState>
        : <div className="table-wrap" tabIndex={0} role="region" aria-label="Activity table">
          <table>
            <thead><tr><th>When</th><th>What happened</th><th>Who</th><th>Asked by</th></tr></thead>
            <tbody>{page.events.map(event => <tr key={event.id}>
              <td><time dateTime={event.occurred_at}>{when.format(new Date(event.occurred_at))}</time></td>
              <td><strong>{auditLabel(event)}</strong></td>
              <td>{auditActor(event)}</td>
              <td>{event.agent_id ? agentLabel(event.agent_id) : "—"}</td>
            </tr>)}</tbody>
          </table>
        </div>}
    </section>}
    {page && (older || page.next_cursor) && <nav className="page-actions page-footer-actions" aria-label="Activity pages">
      {older && <a className="secondary-button" href="/audit">Newest</a>}
      {page.next_cursor && <a className="secondary-button" href={`/audit?before=${encodeURIComponent(page.next_cursor)}`}>Older</a>}
    </nav>}
  </AppShell>;
}

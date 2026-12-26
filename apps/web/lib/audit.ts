import { ACTION_LABELS, type ProposalAction } from "./agent-types.ts";
import { ROLE_LABELS, isRole } from "./workspaces.ts";

export interface AuditEvent {
  id: string;
  occurred_at: string;
  event_type: string;
  target_type: string;
  target_id: string | null;
  outcome: string;
  action_type: string | null;
  agent_id: string | null;
  actor_email: string | null;
  actor_role: string | null;
  is_you: boolean;
}

export interface AuditPage { events: AuditEvent[]; next_cursor: string | null; limit: number; }

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** The page cursor from the address bar, or null when it is missing or not one of ours. */
export function auditCursor(value: string | string[] | undefined): string | null {
  return typeof value === "string" && UUID.test(value) ? value : null;
}

const PROPOSAL_EVENTS: Record<string, string> = {
  "action.proposed": "Asked for approval",
  "action.executed": "Approved",
  "action.rejected": "Rejected",
  "action.expired": "Expired before approval",
};

const EVENTS: Record<string, string> = {
  "business_profile.updated": "Business profile changed",
  "payment_settings.updated": "Payment settings changed",
  "pay_link.created": "Pay link created",
  "payment_claim.dismissed": "Payment claim dismissed",
  "invitation.created": "Member invited",
  "invitation.revoked": "Invitation cancelled",
  "invitation.accepted": "Invitation accepted",
  "member.revoked": "Member removed",
  "employee.login_linked": "Employee linked to a login",
  "employee.login_unlinked": "Employee unlinked from a login",
  "workspace.created": "Workspace created",
  "lead.created": "Lead added",
  "lead.imported": "Leads imported from CSV",
  "quotation.shared": "Quotation link created",
  "quotation.cancelled": "Quotation cancelled",
  "follow_up.dismissed": "Follow-up put off for 3 days",
  "handoff.assigned": "Website chat taken",
  "handoff.resolved": "Website chat resolved",
};

/** What happened, in plain words. An event this page does not know yet still shows, as its raw name. */
export function auditLabel(event: Pick<AuditEvent, "event_type" | "action_type" | "outcome">): string {
  const decision = PROPOSAL_EVENTS[event.event_type];
  if (decision) {
    const action = ACTION_LABELS[event.action_type as ProposalAction];
    return action ? `${decision}: ${action.toLowerCase()}` : decision;
  }
  if (event.event_type === "widget_settings.updated") return event.outcome === "enabled" ? "Website chat settings saved (on)" : "Website chat settings saved (off)";
  if (event.event_type === "workflow_rule.updated") return `Workflow rule turned ${event.outcome === "enabled" ? "on" : "off"}`;
  const role = event.event_type.match(/^member\.role_changed\.(.+)$/u)?.[1];
  if (role) return `Role changed to ${isRole(role) ? ROLE_LABELS[role].toLowerCase() : role}`;
  return EVENTS[event.event_type] ?? event.event_type;
}

export function auditActor(event: Pick<AuditEvent, "is_you" | "actor_email" | "actor_role">): string {
  if (event.is_you) return "You";
  if (event.actor_email) return event.actor_email;
  return event.actor_role && isRole(event.actor_role) ? ROLE_LABELS[event.actor_role] : "Team member";
}

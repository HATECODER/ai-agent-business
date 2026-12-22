"use client";

import { FormEvent, useState } from "react";

import { whatsappUrl } from "@/lib/pay";
import { ROLE_LABELS, assignableRoles, type MembersView, type Role } from "@/lib/workspaces";

import { Link2, MessageCircle, UserPlus, Users, Copy } from "lucide-react";

import { accountFor } from "@/lib/ui-prefs";
import { AppShell } from "./shell/AppShell";
import { StateNotice } from "./ui/Notice";
import { PageHeader } from "./ui/PageHeader";
import { useToast } from "./ui/Toast";

interface Props {
  workspaceName: string;
  roleLabel: string;
  state: "configuration" | "signed_out" | "denied" | "unavailable" | "ready";
  view: MembersView | null;
}

async function send(path: string, method: "POST" | "PUT", body?: unknown): Promise<{ ok: boolean; payload: Record<string, unknown> }> {
  try {
    const response = await fetch(path, {
      method, credentials: "same-origin",
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const payload = response.status === 204 ? {} : ((await response.json()) as Record<string, unknown>);
    return { ok: response.ok, payload };
  } catch {
    return { ok: false, payload: { detail: "Could not reach BizPilot. Try again." } };
  }
}

function detail(payload: Record<string, unknown>, fallback: string): string {
  return typeof payload.detail === "string" ? payload.detail : fallback;
}

/** Members, roles, invitation links and employee logins for the active workspace. */
export function MembersBoard({ workspaceName, roleLabel, state, view }: Props) {
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role>("viewer");
  const [link, setLink] = useState<{ url: string; email: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ tone: "info" | "error"; text: string } | null>(null);
  const toast = useToast();

  async function act(work: () => Promise<{ ok: boolean; payload: Record<string, unknown> }>, done: string) {
    setBusy(true); setNotice(null);
    const result = await work();
    setBusy(false);
    if (!result.ok) { setNotice({ tone: "error", text: detail(result.payload, "That did not work. Try again.") }); return false; }
    setNotice({ tone: "info", text: done });
    return result;
  }

  async function invite(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const result = await act(() => send("/api/bff/invitations", "POST", { email, role }), "Invitation link created. Share it with them; it works once, for 7 days.");
    if (result && typeof result.payload.invite_url === "string") { setLink({ url: result.payload.invite_url, email }); setEmail(""); }
  }

  async function reload(work: () => Promise<{ ok: boolean; payload: Record<string, unknown> }>, done: string) {
    if (await act(work, done)) window.location.reload();
  }

  const message = link ? `You are invited to ${workspaceName} on BizPilot. Sign in with ${link.email} and open: ${link.url}` : "";

  return <AppShell active="members" workspaceName={workspaceName} roleLabel={roleLabel} account={accountFor(state)}>
      <PageHeader icon={Users} eyebrow="Team" title="Members"
        description="Invite staff with their own login and choose what each person can do. Role changes and removals apply on their next click." />
      <StateNotice state={state} subject="members" title="Members" denied="Only owners and admins can see members." />
      {notice && <p className={`notice ${notice.tone}`} role={notice.tone === "error" ? "alert" : "status"}>{notice.text}</p>}
      {state === "ready" && view && <>
        <section className="panel profile-form" aria-label="Members">
          <h2>People with access</h2>
          <ul className="claim-list">
            {view.members.map(member => {
              const editable = view.can_manage && !member.is_you && (member.role !== "owner" || view.can_assign_owner);
              return <li key={member.membership_id} className="claim-row">
                <strong>{member.email ?? "Set up by BizPilot"}{member.is_you ? " (you)" : ""}</strong>
                {editable
                  ? <label>Role<select value={member.role} disabled={busy} onChange={event => reload(() => send(`/api/bff/members/${member.membership_id}/role`, "PUT", { role: event.target.value }), "Role changed.")}>
                      {assignableRoles(view.can_assign_owner).map(option => <option key={option} value={option}>{ROLE_LABELS[option]}</option>)}
                    </select></label>
                  : <span>{ROLE_LABELS[member.role] ?? member.role}</span>}
                {view.can_link_employees && <label>Employee record<select value={member.employee_key ?? ""} disabled={busy} onChange={event => {
                    const key = event.target.value || member.employee_key;
                    if (key) void reload(() => send(`/api/bff/employees/${encodeURIComponent(key)}/login`, "PUT", { membership_id: event.target.value ? member.membership_id : null }), "Employee link saved.");
                  }}>
                  <option value="">Not linked</option>
                  {view.employees.map(employee => <option key={employee.employee_key} value={employee.employee_key}>{employee.name} ({employee.employee_key})</option>)}
                </select></label>}
                {!view.can_link_employees && member.employee_name && <span>Employee: {member.employee_name}</span>}
                {editable && <button type="button" className="danger-button" disabled={busy} onClick={() => {
                  if (window.confirm(`Remove ${member.email ?? "this member"}? They lose access immediately.`)) void reload(() => send(`/api/bff/members/${member.membership_id}/revoke`, "POST"), "Member removed.");
                }}>Remove</button>}
              </li>;
            })}
          </ul>
        </section>
        {view.can_invite && <form className="panel profile-form" onSubmit={invite} aria-label="Invite a member">
          <h2><UserPlus size={18} aria-hidden="true" className="heading-icon" /> Invite someone</h2>
          <p className="answer-meta">BizPilot does not send emails. You get a link to share; it works once, for 7 days, and only for the email you enter.</p>
          <label>Email<input type="email" value={email} required maxLength={254} onChange={event => setEmail(event.target.value)} /></label>
          <label>Role<select value={role} onChange={event => setRole(event.target.value as Role)}>
            {assignableRoles(view.can_assign_owner).map(option => <option key={option} value={option}>{ROLE_LABELS[option]}</option>)}
          </select></label>
          <button type="submit" className="primary-button" disabled={busy}><Link2 size={16} aria-hidden="true" />{busy ? "Working…" : "Create invitation link"}</button>
          {link && <div className="pay-link-panel">
            <code>{link.url}</code>
            <div className="pay-copy-row">
              <button type="button" className="secondary-button" onClick={() => { void navigator.clipboard?.writeText(message).then(() => toast({ title: "Invitation message copied" }), () => toast({ tone: "error", title: "Copy failed", description: "Select the link and copy it manually." })); }}><Copy size={16} aria-hidden="true" />Copy message</button>
              <a className="secondary-button" href={whatsappUrl(message)} target="_blank" rel="noopener noreferrer"><MessageCircle size={16} aria-hidden="true" />Open in WhatsApp</a>
            </div>
          </div>}
          {view.invitations.length > 0 && <>
            <h3>Waiting to join</h3>
            <ul className="claim-list">
              {view.invitations.map(invitation => <li key={invitation.id} className="claim-row">
                <strong>{invitation.email}</strong>
                <span>{ROLE_LABELS[invitation.role] ?? invitation.role} · expires {new Date(invitation.expires_at).toLocaleDateString("en-GB")}</span>
                <button type="button" className="secondary-button" disabled={busy} onClick={() => void reload(() => send(`/api/bff/invitations/${invitation.id}/revoke`, "POST"), "Invitation cancelled.")}>Cancel</button>
              </li>)}
            </ul>
          </>}
        </form>}
      </>}
  </AppShell>;
}

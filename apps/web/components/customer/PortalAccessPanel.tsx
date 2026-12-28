"use client";

import { Copy, MessageCircle, UserRoundCheck } from "lucide-react";
import { FormEvent, useCallback, useEffect, useState } from "react";

import {
  portalInviteMessage, portalLinkLabel, portalQuery,
  type CreatedPortalInvite, type PortalAccess, type PortalTarget,
} from "@/lib/customer-area";
import { whatsappUrl } from "@/lib/pay";
import { detail, send } from "@/lib/send";
import { useToast } from "../ui/Toast";

const day = (iso: string) => new Date(iso).toLocaleDateString("en-GB");

/** Staff side of the customer portal: who can open this record, invite them, or take access away. */
export function PortalAccessPanel({ target, canManage }: { target: PortalTarget; canManage: boolean }) {
  const toast = useToast();
  const [access, setAccess] = useState<PortalAccess | null>(null);
  const [failed, setFailed] = useState(false);
  const [email, setEmail] = useState("");
  const [created, setCreated] = useState<CreatedPortalInvite | null>(null);
  const [busy, setBusy] = useState(false);
  const query = portalQuery(target);

  const load = useCallback(async () => {
    try {
      const response = await fetch(`/api/bff/customer-portal?${query}`, { credentials: "same-origin", cache: "no-store" });
      if (!response.ok) { setFailed(true); return; }
      setAccess((await response.json()) as PortalAccess); setFailed(false);
    } catch { setFailed(true); }
  }, [query]);

  useEffect(() => { void load(); }, [load]);

  async function act(path: string, body: unknown, done: string): Promise<Record<string, unknown> | null> {
    setBusy(true);
    const result = await send(path, "POST", body);
    setBusy(false);
    if (!result.ok) { toast({ tone: "error", title: "Not changed", description: detail(result.payload, "Try again.") }); return null; }
    toast({ title: done });
    await load();
    return result.payload;
  }

  async function invite(event: FormEvent) {
    event.preventDefault();
    const payload = await act("/api/bff/customer-portal/invitations", { ...target, email: email.trim() || undefined }, "Invitation link created");
    if (payload && typeof payload.invite_url === "string") { setCreated(payload as unknown as CreatedPortalInvite); setEmail(""); }
  }

  if (failed && !access) return null; // the API refuses roles that cannot see leads: show nothing
  const message = created ? portalInviteMessage(created.invite_url) : "";
  return <section className="panel purchase-section portal-panel" aria-labelledby="portal-title">
    <h2 id="portal-title"><UserRoundCheck size={18} aria-hidden="true" className="heading-icon" /> Customer portal</h2>
    <p className="muted-small">A portal account lets this customer sign in and see their own quotations, orders and bills from your shop. Nothing else.</p>
    {!access ? <p className="muted-small">Loading…</p> : <>
      {access.links.length === 0 ? <p className="muted-small">No portal account can open this yet.</p>
        : <ul className="claim-list">
          {access.links.map(link => <li key={link.id} className="claim-row">
            <strong>{portalLinkLabel(link)}</strong>
            <span>Since {day(link.created_at)}</span>
            {canManage && <button type="button" className="danger-button" disabled={busy} onClick={() => {
              if (window.confirm("Remove this access? The customer stops seeing it on their next visit.")) void act(`/api/bff/customer-portal/links/${link.id}/revoke`, undefined, "Access removed");
            }}>Remove</button>}
          </li>)}
        </ul>}
      {access.invitations.length > 0 && <>
        <h3>Waiting to join</h3>
        <ul className="claim-list">
          {access.invitations.map(invitation => <li key={invitation.id} className="claim-row">
            <strong>{invitation.email ?? "Anyone with the link"}</strong>
            <span>Expires {day(invitation.expires_at)}</span>
            {canManage && <button type="button" className="secondary-button" disabled={busy} onClick={() => void act(`/api/bff/customer-portal/invitations/${invitation.id}/revoke`, undefined, "Invitation cancelled")}>Cancel</button>}
          </li>)}
        </ul>
      </>}
    </>}
    {canManage && <form className="portal-invite" onSubmit={invite} aria-label="Invite to customer portal">
      <label>Customer&rsquo;s email (optional)<input type="email" value={email} maxLength={254} placeholder="Only this email can accept" onChange={event => setEmail(event.target.value)} /></label>
      <button type="submit" className="primary-button" disabled={busy}>{busy ? "Working…" : "Invite to customer portal"}</button>
      <p className="answer-meta">BizPilot sends nothing. You get a link to share; it works once, for 7 days. With an email, only that sign-in can accept.</p>
    </form>}
    {created && <div className="pay-link-panel">
      <code>{created.invite_url}</code>
      <div className="pay-copy-row">
        <button type="button" className="secondary-button" onClick={() => { void navigator.clipboard?.writeText(message).then(() => toast({ title: "Invitation message copied" }), () => toast({ tone: "error", title: "Copy failed", description: "Select the link and copy it manually." })); }}><Copy size={16} aria-hidden="true" />Copy message</button>
        <a className="secondary-button" href={whatsappUrl(message)} target="_blank" rel="noopener noreferrer"><MessageCircle size={16} aria-hidden="true" />Open in WhatsApp</a>
      </div>
    </div>}
  </section>;
}

"use client";

import { useState } from "react";

/** Accept an invitation with the signed-in login; the invited email must match. */
export function JoinInvite({ token, email }: { token: string; email: string }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function join() {
    setBusy(true); setError("");
    try {
      const response = await fetch("/api/bff/invitations/accept", {
        method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token }),
      });
      if (response.ok) { window.location.assign("/dashboard"); return; }
      const payload = (await response.json()) as { detail?: unknown };
      setError(typeof payload.detail === "string" ? payload.detail : "This invitation could not be accepted.");
    } catch {
      setError("Could not reach BizPilot. Try again.");
    }
    setBusy(false);
  }

  return <section className="panel pay-card">
    <h1>Join a workspace</h1>
    <p>You were invited to a BizPilot workspace.{email ? ` You are signed in as ${email}; the invitation must be for this email.` : ""}</p>
    <button type="button" className="primary-button" disabled={busy} onClick={join}>{busy ? "Joining…" : "Accept invitation"}</button>
    {error && <p className="notice error" role="alert">{error} <a href="/auth/logout">Sign out</a> to use another email.</p>}
  </section>;
}

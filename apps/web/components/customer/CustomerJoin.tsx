"use client";

import { useState } from "react";

import type { LinkResponse } from "@/lib/customer-area";

/** Accept a shop's customer invitation with the signed-in login. */
export function CustomerJoin({ token, email }: { token: string; email: string }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function accept() {
    setBusy(true); setError("");
    try {
      const response = await fetch("/api/my/links", {
        method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ kind: "invite", token }),
      });
      const payload = (await response.json()) as Partial<LinkResponse> & { detail?: unknown };
      if (response.ok && typeof payload.shop_id === "string") { window.location.assign(`/my/${payload.shop_id}`); return; }
      setError(typeof payload.detail === "string" ? payload.detail : "This invitation could not be accepted.");
    } catch {
      setError("Could not reach BizPilot. Try again.");
    }
    setBusy(false);
  }

  return <section className="panel pay-card">
    <span className="eyebrow">Customer invitation</span>
    <h1>See your orders from this shop</h1>
    <p>A shop invited you to see your quotations, orders and invoices in your BizPilot customer account.{email ? ` You are signed in as ${email}.` : ""}</p>
    <p className="answer-meta">The shop can see that you accepted. You can still only see your own orders, nothing else of the shop’s.</p>
    <button type="button" className="primary-button" disabled={busy} onClick={accept}>{busy ? "Saving…" : "Accept invitation"}</button>
    {error && <p className="notice error" role="alert">{error} <a href="/auth/logout">Sign out</a> to use another email.</p>}
  </section>;
}

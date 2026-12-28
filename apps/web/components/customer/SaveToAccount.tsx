"use client";

import { BookmarkPlus } from "lucide-react";
import { useState } from "react";

import type { LinkResponse } from "@/lib/customer-area";

type Kind = "quote" | "pay";

/** On a quotation or pay link: keep this one document in the visitor's customer account. */
export function SaveToAccount({ kind, token, signedIn }: { kind: Kind; token: string; signedIn: boolean }) {
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState<LinkResponse | null>(null);
  const [error, setError] = useState("");
  const what = kind === "quote" ? "quotation" : "bill";
  const back = encodeURIComponent(`/${kind === "quote" ? "q" : "pay"}/${token}`);

  async function save() {
    setBusy(true); setError("");
    try {
      const response = await fetch("/api/my/links", {
        method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ kind, token }),
      });
      const payload = (await response.json()) as Partial<LinkResponse> & { detail?: unknown };
      if (response.ok && typeof payload.shop_id === "string") setSaved(payload as LinkResponse);
      else setError(typeof payload.detail === "string" ? payload.detail : `This ${what} could not be saved.`);
    } catch {
      setError("Could not reach BizPilot. Try again.");
    }
    setBusy(false);
  }

  return <section className="save-account" aria-label="Customer account">
    <BookmarkPlus size={18} aria-hidden="true" />
    {saved ? <p role="status">{saved.message} <a href={`/my/${saved.shop_id}`}>Open in your account</a></p>
      : signedIn ? <>
        <p>Keep this {what} in your BizPilot customer account, to find it again later.</p>
        <button type="button" className="secondary-button small" disabled={busy} onClick={save}>{busy ? "Saving…" : "Save to my account"}</button>
      </> : <p>Want to find this {what} again later? <a href={`/auth/login?returnTo=${back}`}>Sign in</a> or <a href={`/auth/login?screen_hint=signup&returnTo=${back}`}>create a customer account</a>, then save it.</p>}
    {error && <p className="notice error" role="alert">{error}</p>}
  </section>;
}

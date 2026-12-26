"use client";

import { FormEvent, useState } from "react";
import { Copy, MessageSquareText } from "lucide-react";

import { detail, send } from "@/lib/send";
import { accountFor } from "@/lib/ui-prefs";
import { embedSnippet, type WidgetSettings } from "@/lib/widget";
import { AppShell } from "./shell/AppShell";
import { MetricCard } from "./ui/EmptyState";
import { Notice, StateNotice } from "./ui/Notice";
import { PageHeader } from "./ui/PageHeader";
import { useToast } from "./ui/Toast";
import { useUnsavedGuard } from "./ui/useUnsavedGuard";

interface Props {
  workspaceName: string;
  roleLabel: string;
  state: "configuration" | "signed_out" | "denied" | "unavailable" | "not_found" | "ready";
  settings: WidgetSettings | null;
  appUrl: string;
}

/** Switch the website chat on, say which websites may show it, and copy the line to paste there. */
export function WidgetSettingsForm({ workspaceName, roleLabel, state, settings, appUrl }: Props) {
  const [saved, setSaved] = useState(settings);
  return <AppShell active="widget" workspaceName={workspaceName} roleLabel={roleLabel} account={accountFor(state)}>
    <PageHeader icon={MessageSquareText} eyebrow="Settings" title="Website chat"
      description="An assistant on your own website that answers product, price and delivery questions from your catalog. It never gives discounts, never shows stock counts, and saves interested visitors to Leads." />
    <StateNotice state={state} subject="website chat settings" title="Website chat" denied="Only owners and admins can change the website chat." />
    {saved && <>
      {!saved.ready && <Notice tone="warning" title="Not ready to go live">The visitor check (Cloudflare Turnstile) is not set up on the server yet, so no chat can start. You can still save your settings.</Notice>}
      <section className="metric-grid" aria-label="Chat today">
        <MetricCard label="Customer messages today" value={`${saved.messages_today} of ${saved.daily_message_cap}`} icon={MessageSquareText} tone={saved.messages_today >= saved.daily_message_cap ? "warning" : "brand"} hint="When the limit is reached, visitors are asked to use WhatsApp" />
      </section>
      <Form key={saved.record_version} settings={saved} onSaved={setSaved} />
      {saved.public_key && <Embed snippet={embedSnippet(appUrl, saved.public_key)} />}
    </>}
  </AppShell>;
}

function Form({ settings, onSaved }: { settings: WidgetSettings; onSaved: (value: WidgetSettings) => void }) {
  const [enabled, setEnabled] = useState(settings.enabled);
  const [origins, setOrigins] = useState(settings.allowed_origins.join("\n"));
  const [english, setEnglish] = useState(settings.greeting_en);
  const [bangla, setBangla] = useState(settings.greeting_bn);
  const [cap, setCap] = useState(String(settings.daily_message_cap));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const toast = useToast();
  useUnsavedGuard(enabled !== settings.enabled || origins !== settings.allowed_origins.join("\n") || english !== settings.greeting_en
    || bangla !== settings.greeting_bn || cap !== String(settings.daily_message_cap));

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true); setError("");
    const result = await send("/api/bff/widget-settings", "PUT", {
      enabled, allowed_origins: origins.split(/\s+/u).filter(Boolean), greeting_en: english, greeting_bn: bangla,
      daily_message_cap: Number(cap), record_version: settings.public_key ? settings.record_version : 0,
    });
    setBusy(false);
    if (!result.ok) { setError(detail(result.payload, "Check the website addresses. Each must look like https://myshop.com")); return; }
    toast({ title: "Website chat saved" });
    onSaved(result.payload as unknown as WidgetSettings);
  }

  return <form className="panel profile-form" onSubmit={save} aria-label="Website chat settings">
    <h2>Settings</h2>
    <label className="checkbox-label"><input type="checkbox" checked={enabled} onChange={event => setEnabled(event.target.checked)} />Show the chat on my website</label>
    <label>Your website addresses, one per line (up to 5)<textarea rows={3} value={origins} placeholder="https://myshop.com" onChange={event => setOrigins(event.target.value)} /></label>
    <div className="profile-row">
      <label className="profile-field"><span>Greeting in Bangla</span><input type="text" maxLength={200} value={bangla} onChange={event => setBangla(event.target.value)} /></label>
      <label className="profile-field"><span>Greeting in English</span><input type="text" maxLength={200} value={english} onChange={event => setEnglish(event.target.value)} /></label>
      <label className="profile-field"><span>Customer messages allowed per day</span><input type="number" min={1} max={2000} required value={cap} onChange={event => setCap(event.target.value)} /></label>
    </div>
    {error && <p className="proposal-error" role="alert">{error}</p>}
    <div className="page-actions"><button type="submit" className="primary-button" disabled={busy}>{busy ? "Saving…" : "Save"}</button></div>
  </form>;
}

function Embed({ snippet }: { snippet: string }) {
  const toast = useToast();
  const copy = () => navigator.clipboard.writeText(snippet).then(
    () => toast({ title: "Copied", description: "Paste it before </body> on your website." }),
    () => toast({ tone: "error", title: "Copy failed", description: "Select the line and copy it yourself." }));
  return <section className="panel purchase-section" aria-labelledby="embed-title">
    <h2 id="embed-title">Add it to your website</h2>
    <p className="muted-small">Paste this line before <code>&lt;/body&gt;</code>. The chat only opens on the addresses you saved above.</p>
    <pre className="snippet" tabIndex={0}>{snippet}</pre>
    <div className="page-actions"><button type="button" className="secondary-button" onClick={() => void copy()}><Copy size={16} aria-hidden="true" />Copy</button></div>
  </section>;
}

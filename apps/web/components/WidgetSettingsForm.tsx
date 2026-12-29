"use client";

import { FormEvent, useState } from "react";
import { Copy, MessageSquareText } from "lucide-react";

import { detail, send } from "@/lib/send";
import { accountFor } from "@/lib/ui-prefs";
import { chatLink, embedSnippet, splitOrigins, type WidgetSettings } from "@/lib/widget";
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
  const now = splitOrigins(saved?.allowed_origins ?? [], appUrl);
  return <AppShell active="widget" workspaceName={workspaceName} roleLabel={roleLabel} account={accountFor(state)}>
    <PageHeader icon={MessageSquareText} eyebrow="Settings" title="Customer chat"
      description="Your customers ask, and the sales agent answers product, price and delivery questions from your catalog. Share a chat link, or add the chat to your own website. It never gives discounts, never shows stock counts, and saves interested visitors to Leads." />
    <StateNotice state={state} subject="customer chat settings" title="Customer chat" denied="Only owners and admins can change the customer chat." />
    {saved && <>
      {!saved.ready && <Notice tone="warning" title="Not ready to go live">The visitor check (Cloudflare Turnstile) is not set up on the server yet, so no chat can start. You can still save your settings.</Notice>}
      <section className="metric-grid" aria-label="Chat today">
        <MetricCard label="Customer messages today" value={`${saved.messages_today} of ${saved.daily_message_cap}`} icon={MessageSquareText} tone={saved.messages_today >= saved.daily_message_cap ? "warning" : "brand"} hint="When the limit is reached, visitors are asked to use WhatsApp" />
      </section>
      <Form key={saved.record_version} settings={saved} appUrl={appUrl} onSaved={setSaved} />
      {saved.public_key && saved.enabled && now.hosted && <Share title="Your chat link" text={chatLink(appUrl, saved.public_key)} hint="Put it in your Facebook page, WhatsApp or anywhere customers find you. They need no login." />}
      {saved.public_key && now.websites.length > 0 && <Share title="Add it to your website" text={embedSnippet(appUrl, saved.public_key)} hint="Paste this line before </body>. The chat only opens on the addresses you saved above." />}
    </>}
  </AppShell>;
}

function Form({ settings, appUrl, onSaved }: { settings: WidgetSettings; appUrl: string; onSaved: (value: WidgetSettings) => void }) {
  const [enabled, setEnabled] = useState(settings.enabled);
  const before = splitOrigins(settings.allowed_origins, appUrl);
  const [hosted, setHosted] = useState(before.hosted || !settings.public_key); // suggested the first time
  const [origins, setOrigins] = useState(before.websites.join("\n"));
  const [english, setEnglish] = useState(settings.greeting_en);
  const [bangla, setBangla] = useState(settings.greeting_bn);
  const [cap, setCap] = useState(String(settings.daily_message_cap));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const toast = useToast();
  useUnsavedGuard(enabled !== settings.enabled || origins !== before.websites.join("\n") || (settings.public_key !== null && hosted !== before.hosted) || english !== settings.greeting_en
    || bangla !== settings.greeting_bn || cap !== String(settings.daily_message_cap));

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true); setError("");
    const result = await send("/api/bff/widget-settings", "PUT", {
      enabled, allowed_origins: [...(hosted && appUrl ? [appUrl] : []), ...origins.split(/\s+/u).filter(Boolean)], greeting_en: english, greeting_bn: bangla,
      daily_message_cap: Number(cap), record_version: settings.public_key ? settings.record_version : 0,
    });
    setBusy(false);
    if (!result.ok) { setError(detail(result.payload, "Check the website addresses. Each must look like https://myshop.com")); return; }
    toast({ title: "Customer chat saved" });
    onSaved(result.payload as unknown as WidgetSettings);
  }

  return <form className="panel profile-form" onSubmit={save} aria-label="Customer chat settings">
    <h2>Settings</h2>
    <label className="checkbox-label"><input type="checkbox" checked={enabled} onChange={event => setEnabled(event.target.checked)} />Let customers chat with my sales agent</label>
    <label className="checkbox-label"><input type="checkbox" checked={hosted} onChange={event => setHosted(event.target.checked)} />Give me a chat link to share (no website needed)</label>
    <label>Your website addresses, if you have a website (one per line, up to 4)<textarea rows={3} value={origins} placeholder="https://myshop.com" onChange={event => setOrigins(event.target.value)} /></label>
    <div className="profile-row">
      <label className="profile-field"><span>Greeting in Bangla</span><input type="text" maxLength={200} value={bangla} onChange={event => setBangla(event.target.value)} /></label>
      <label className="profile-field"><span>Greeting in English</span><input type="text" maxLength={200} value={english} onChange={event => setEnglish(event.target.value)} /></label>
      <label className="profile-field"><span>Customer messages allowed per day</span><input type="number" min={1} max={2000} required value={cap} onChange={event => setCap(event.target.value)} /></label>
    </div>
    {error && <p className="proposal-error" role="alert">{error}</p>}
    <div className="page-actions"><button type="submit" className="primary-button" disabled={busy}>{busy ? "Saving…" : "Save"}</button></div>
  </form>;
}

function Share({ title, text, hint }: { title: string; text: string; hint: string }) {
  const toast = useToast();
  const copy = () => navigator.clipboard.writeText(text).then(
    () => toast({ title: "Copied" }),
    () => toast({ tone: "error", title: "Copy failed", description: "Select the line and copy it yourself." }));
  return <section className="panel purchase-section" aria-label={title}>
    <h2>{title}</h2>
    <p className="muted-small">{hint}</p>
    <pre className="snippet" tabIndex={0}>{text}</pre>
    <div className="page-actions"><button type="button" className="secondary-button" onClick={() => void copy()}><Copy size={16} aria-hidden="true" />Copy</button></div>
  </section>;
}

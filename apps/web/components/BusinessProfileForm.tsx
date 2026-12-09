"use client";

import { useState } from "react";

import type { BusinessProfile, BusinessProfileInput, ProfileChannel, ProfileLanguage, ProfileTone } from "@/lib/agent-types";
import { PROFILE_CHANNELS, PROFILE_TEXT_LIMITS } from "@/lib/agent-types";
import type { PaymentSettings } from "@/lib/pay";
import { AppSidebar } from "./AppSidebar";
import { PaymentSettingsForm } from "./PaymentSettingsForm";

interface Props {
  workspaceName: string;
  roleLabel: string;
  state: "configuration" | "signed_out" | "denied" | "unavailable" | "ready";
  profile: BusinessProfile | null;
  canEdit: boolean;
  payment?: PaymentSettings | null;
  canEditPayment?: boolean;
}

const EMPTY: BusinessProfileInput = {
  shop_name: "", tagline: "", tone: "friendly", draft_language: "match", channels: [],
  delivery_info: "", payment_methods: "", return_policy: "", contact_info: "", hashtags: "",
};

const CHANNEL_LABELS: Record<ProfileChannel, string> = {
  facebook: "Facebook", instagram: "Instagram", whatsapp: "WhatsApp", website: "Website", daraz: "Daraz", shop: "Physical shop",
};

type TextField = keyof typeof PROFILE_TEXT_LIMITS;

const TEXT_FIELDS: { key: TextField; label: string; hint: string; long?: boolean }[] = [
  { key: "shop_name", label: "Shop name", hint: "Used in every post and message." },
  { key: "tagline", label: "Tagline", hint: "A short line customers know you by." },
  { key: "delivery_info", label: "Delivery", hint: "e.g. Dhaka 1–2 days (70 tk), outside Dhaka 3–5 days (130 tk)", long: true },
  { key: "payment_methods", label: "Payment methods", hint: "e.g. Cash on delivery, bKash, Nagad" },
  { key: "return_policy", label: "Return / exchange policy", hint: "e.g. Exchange within 3 days with tag", long: true },
  { key: "contact_info", label: "Contact", hint: "Page name, WhatsApp number or phone shown in drafts" },
  { key: "hashtags", label: "Hashtags", hint: "e.g. #NupurFashion #DhakaFashion" },
];

export function BusinessProfileForm({ workspaceName, roleLabel, state, profile, canEdit, payment, canEditPayment }: Props) {
  const [form, setForm] = useState<BusinessProfileInput>(profile ? { ...EMPTY, ...profile } : EMPTY);
  const [savedAt, setSavedAt] = useState(profile?.updated_at ?? null);
  const [notice, setNotice] = useState<{ tone: "info" | "error"; text: string } | null>(null);
  const [saving, setSaving] = useState(false);

  function set<K extends keyof BusinessProfileInput>(key: K, value: BusinessProfileInput[K]) {
    setForm(current => ({ ...current, [key]: value }));
  }

  function toggleChannel(channel: ProfileChannel) {
    set("channels", form.channels.includes(channel) ? form.channels.filter(c => c !== channel) : [...form.channels, channel]);
  }

  async function save(event: React.FormEvent) {
    event.preventDefault();
    setNotice(null);
    setSaving(true);
    try {
      const response = await fetch("/api/bff/business-profile", {
        method: "PUT", credentials: "same-origin",
        headers: { "Content-Type": "application/json" }, body: JSON.stringify(form),
      });
      const payload = await response.json() as { profile?: BusinessProfile; detail?: unknown };
      if (!response.ok || !payload.profile) {
        setNotice({ tone: "error", text: typeof payload.detail === "string" ? payload.detail : "Save failed. Check the fields and try again." });
        return;
      }
      setForm({ ...EMPTY, ...payload.profile });
      setSavedAt(payload.profile.updated_at);
      setNotice({ tone: "info", text: "Saved. Your drafting agents will use this from the next message." });
    } catch {
      setNotice({ tone: "error", text: "Save failed. Try again in a minute." });
    } finally {
      setSaving(false);
    }
  }

  return <div className="app-shell">
    <AppSidebar active="profile" workspaceName={workspaceName} roleLabel={roleLabel} />
    <main className="main-content">
      <header className="page-header">
        <div>
          <span className="eyebrow">Brand voice</span>
          <h1>Business profile</h1>
          <p>Tell your agents who you are once. Social Media, Content, Campaign, SEO, Ads, Marketing and Invoice agents use these facts in every draft, so you stop retyping your shop name, delivery charges and payment options.</p>
        </div>
      </header>
      {state === "signed_out" && <section className="notice warning"><strong>Sign in required</strong><span><a href="/auth/login">Sign in</a> to see your profile.</span></section>}
      {state === "denied" && <section className="notice warning"><strong>Access denied</strong><span>Your role cannot view the business profile. <a href="/start">Choose another workspace</a></span></section>}
      {(state === "unavailable" || state === "configuration") && <section className="notice error"><strong>Profile unavailable</strong><span>Try again in a minute.</span></section>}
      {state === "ready" && <form className="panel profile-form" onSubmit={save}>
        {!canEdit && <p className="notice info">Only the owner or an admin can change the profile. You can view it.</p>}
        <fieldset disabled={!canEdit || saving}>
          {TEXT_FIELDS.map(field => <label key={field.key} className="profile-field">
            <span>{field.label}</span>
            {field.long
              ? <textarea rows={2} maxLength={PROFILE_TEXT_LIMITS[field.key]} value={form[field.key]} onChange={e => set(field.key, e.target.value)} />
              : <input type="text" maxLength={PROFILE_TEXT_LIMITS[field.key]} value={form[field.key]} required={field.key === "shop_name"} minLength={field.key === "shop_name" ? 2 : undefined} onChange={e => set(field.key, e.target.value)} />}
            <small>{field.hint}</small>
          </label>)}
          <div className="profile-row">
            <label className="profile-field"><span>Tone</span>
              <select value={form.tone} onChange={e => set("tone", e.target.value as ProfileTone)}>
                <option value="friendly">Friendly</option>
                <option value="professional">Professional</option>
                <option value="playful">Playful</option>
              </select>
            </label>
            <label className="profile-field"><span>Draft language</span>
              <select value={form.draft_language} onChange={e => set("draft_language", e.target.value as ProfileLanguage)}>
                <option value="match">Same as my question</option>
                <option value="bangla">Bangla (বাংলা)</option>
                <option value="banglish">Banglish</option>
                <option value="english">English</option>
              </select>
            </label>
          </div>
          <div className="profile-field"><span>Where you sell</span>
            <div className="channel-options">
              {PROFILE_CHANNELS.map(channel => <label key={channel} className="check-filter">
                <input type="checkbox" checked={form.channels.includes(channel)} onChange={() => toggleChannel(channel)} /> {CHANNEL_LABELS[channel]}
              </label>)}
            </div>
          </div>
          {notice && <p className={`notice ${notice.tone}`} role="status">{notice.text}</p>}
          {canEdit && <div className="proposal-actions">
            <button type="submit" className="primary-button">{saving ? "Saving…" : "Save profile"}</button>
            {savedAt && <span className="answer-meta">Last saved {new Date(savedAt).toLocaleString("en-BD", { timeZone: "Asia/Dhaka" })}</span>}
          </div>}
        </fieldset>
      </form>}
      {state === "ready" && payment && <PaymentSettingsForm initial={payment} canEdit={Boolean(canEditPayment)} />}
    </main>
  </div>;
}

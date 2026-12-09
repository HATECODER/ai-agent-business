"use client";

import { FormEvent, useState } from "react";

import type { PaymentSettings } from "@/lib/pay";

const EMPTY: PaymentSettings = { bkash_number: null, bkash_type: "payment", nagad_number: null, cod_enabled: false, pay_note: "" };

/** Where customers pay you from a pay link. Only owners and admins can change it. */
export function PaymentSettingsForm({ initial, canEdit }: { initial: PaymentSettings | null; canEdit: boolean }) {
  const [form, setForm] = useState<PaymentSettings>(initial ?? EMPTY);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true); setNotice(""); setError("");
    try {
      const response = await fetch("/api/bff/payment-settings", {
        method: "PUT", credentials: "same-origin", headers: { "Content-Type": "application/json" }, body: JSON.stringify(form),
      });
      const payload = (await response.json()) as PaymentSettings | { detail?: unknown };
      if (!response.ok || !("cod_enabled" in payload)) {
        setError("detail" in payload && typeof payload.detail === "string" ? payload.detail : "Check the numbers and try again.");
        return;
      }
      setForm(payload); setNotice("Saved. New pay links show these options.");
    } catch { setError("Could not save. Try again."); } finally { setSaving(false); }
  }

  return <form className="panel profile-form" onSubmit={save} aria-label="Payment options for pay links">
    <fieldset disabled={!canEdit || saving}>
      <legend>Payment options for pay links</legend>
      <p className="answer-meta">Customers who open a pay link see these. They pay you directly; BizPilot never touches the money.{canEdit ? "" : " Only owners and admins can change them."}</p>
      <label>bKash number<input value={form.bkash_number ?? ""} inputMode="tel" placeholder="01XXXXXXXXX" onChange={event => setForm({ ...form, bkash_number: event.target.value || null })} /></label>
      <label>bKash account type<select value={form.bkash_type} onChange={event => setForm({ ...form, bkash_type: event.target.value === "send_money" ? "send_money" : "payment" })}>
        <option value="payment">Merchant account (customer uses Make Payment)</option>
        <option value="send_money">Personal account (customer uses Send Money)</option>
      </select></label>
      <label>Nagad number<input value={form.nagad_number ?? ""} inputMode="tel" placeholder="01XXXXXXXXX" onChange={event => setForm({ ...form, nagad_number: event.target.value || null })} /></label>
      <label className="checkbox-label"><input type="checkbox" checked={form.cod_enabled} onChange={event => setForm({ ...form, cod_enabled: event.target.checked })} /> Offer cash on delivery</label>
      <label>Note for customers (optional)<input value={form.pay_note} maxLength={200} onChange={event => setForm({ ...form, pay_note: event.target.value })} placeholder="e.g. Delivery charge is included." /></label>
      {canEdit && <button type="submit" className="primary-button">{saving ? "Saving…" : "Save payment options"}</button>}
      {notice && <p className="notice info" role="status">{notice}</p>}
      {error && <p className="notice error" role="alert">{error}</p>}
    </fieldset>
  </form>;
}

"use client";

import { FormEvent, useState } from "react";

import type { PaymentSettings } from "@/lib/pay";
import { isDirty, mobileError } from "@/lib/table";
import { useToast } from "./ui/Toast";
import { useUnsavedGuard } from "./ui/useUnsavedGuard";

const EMPTY: PaymentSettings = { bkash_number: null, bkash_type: "payment", nagad_number: null, cod_enabled: false, pay_note: "" };

/** Where customers pay you from a pay link. Only owners and admins can change it. */
export function PaymentSettingsForm({ initial, canEdit }: { initial: PaymentSettings | null; canEdit: boolean }) {
  const [form, setForm] = useState<PaymentSettings>(initial ?? EMPTY);
  const [saved, setSaved] = useState<PaymentSettings>(initial ?? EMPTY);
  const [touched, setTouched] = useState<{ bkash?: boolean; nagad?: boolean }>({});
  const bkashError = mobileError(form.bkash_number);
  const nagadError = mobileError(form.nagad_number);
  const dirty = canEdit && isDirty(form, saved);
  useUnsavedGuard(dirty);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const toast = useToast();

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (bkashError || nagadError) { setTouched({ bkash: true, nagad: true }); return; }
    setSaving(true); setError("");
    try {
      const response = await fetch("/api/bff/payment-settings", {
        method: "PUT", credentials: "same-origin", headers: { "Content-Type": "application/json" }, body: JSON.stringify(form),
      });
      const payload = (await response.json()) as PaymentSettings | { detail?: unknown };
      if (!response.ok || !("cod_enabled" in payload)) {
        setError("detail" in payload && typeof payload.detail === "string" ? payload.detail : "Check the numbers and try again.");
        return;
      }
      setForm(payload); setSaved(payload); toast({ title: "Payment options saved", description: "New pay links show these options." });
    } catch { setError("Could not save. Try again."); } finally { setSaving(false); }
  }

  return <form className="panel profile-form" onSubmit={save} aria-label="Payment options for pay links">
    <fieldset disabled={!canEdit || saving}>
      <legend>Payment options for pay links</legend>
      <p className="answer-meta">Customers who open a pay link see these. They pay you directly; BizPilot never touches the money.{canEdit ? "" : " Only owners and admins can change them."}</p>
      <label>bKash number<input value={form.bkash_number ?? ""} inputMode="tel" autoComplete="tel" placeholder="01XXXXXXXXX"
        aria-invalid={touched.bkash && bkashError ? true : undefined} aria-describedby={touched.bkash && bkashError ? "bkash-error" : undefined}
        onBlur={() => setTouched(value => ({ ...value, bkash: true }))} onChange={event => setForm({ ...form, bkash_number: event.target.value || null })} />
        {touched.bkash && bkashError && <span className="field-error" id="bkash-error">{bkashError}</span>}</label>
      <label>bKash account type<select value={form.bkash_type} onChange={event => setForm({ ...form, bkash_type: event.target.value === "send_money" ? "send_money" : "payment" })}>
        <option value="payment">Merchant account (customer uses Make Payment)</option>
        <option value="send_money">Personal account (customer uses Send Money)</option>
      </select></label>
      <label>Nagad number<input value={form.nagad_number ?? ""} inputMode="tel" autoComplete="tel" placeholder="01XXXXXXXXX"
        aria-invalid={touched.nagad && nagadError ? true : undefined} aria-describedby={touched.nagad && nagadError ? "nagad-error" : undefined}
        onBlur={() => setTouched(value => ({ ...value, nagad: true }))} onChange={event => setForm({ ...form, nagad_number: event.target.value || null })} />
        {touched.nagad && nagadError && <span className="field-error" id="nagad-error">{nagadError}</span>}</label>
      <label className="checkbox-label"><input type="checkbox" checked={form.cod_enabled} onChange={event => setForm({ ...form, cod_enabled: event.target.checked })} /> Offer cash on delivery</label>
      <label>Note for customers (optional)<input value={form.pay_note} maxLength={200} onChange={event => setForm({ ...form, pay_note: event.target.value })} placeholder="e.g. Delivery charge is included." /></label>
      {canEdit && <div className="form-actions">
        <button type="submit" className="primary-button" disabled={!dirty}>{saving ? "Saving…" : "Save payment options"}</button>
        {dirty && <span className="unsaved-hint" role="status">Unsaved changes</span>}
      </div>}
      {error && <p className="notice error" role="alert">{error}</p>}
    </fieldset>
  </form>;
}

"use client";

import { FormEvent, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { Bot, FileUp, Plus, SearchX, Target } from "lucide-react";

import { taka } from "@/lib/dashboard";
import { BAND_NAMES, LEAD_SOURCES, SOURCE_NAMES, STATUS_NAMES, phoneText, pipeline, type Band, type Lead, type LeadList, type LeadSource } from "@/lib/leads";
import { detail, send, type SendResult } from "@/lib/send";
import { accountFor } from "@/lib/ui-prefs";
import { AppShell } from "./shell/AppShell";
import { EmptyState } from "./ui/EmptyState";
import { StateNotice } from "./ui/Notice";
import { PageHeader } from "./ui/PageHeader";
import { useToast } from "./ui/Toast";

interface Props {
  workspaceName: string;
  roleLabel: string;
  state: "configuration" | "signed_out" | "denied" | "unavailable" | "not_found" | "ready";
  list: LeadList | null;
  canManage: boolean;
}

export function BandChip({ lead }: { lead: Pick<Lead, "band" | "score"> }) {
  return <span className={`status-pill band-${lead.band}`}>{BAND_NAMES[lead.band]} · {lead.score}</span>;
}

/** The lead pipeline: one column per status, highest score first. */
export function LeadsBoard({ workspaceName, roleLabel, state, list, canManage }: Props) {
  const [query, setQuery] = useState("");
  const [band, setBand] = useState<Band | "all">("all");
  const [source, setSource] = useState<LeadSource | "all">("all");
  const [panel, setPanel] = useState<"add" | "import" | null>(null);
  const leads = list?.leads ?? [];
  const visible = useMemo(() => {
    const words = query.trim().toLowerCase();
    return (list?.leads ?? []).filter(lead => (band === "all" || lead.band === band) && (source === "all" || lead.source === source)
      && (!words || `${lead.name} ${lead.lead_key} ${lead.interest} ${lead.phone ?? lead.phone_last4 ?? ""}`.toLowerCase().includes(words)));
  }, [list, query, band, source]);

  return <AppShell active="leads" workspaceName={workspaceName} roleLabel={roleLabel} account={accountFor(state)}>
    <PageHeader icon={Target} eyebrow="Revenue" title="Leads"
      description="People who asked about your products. The score follows fixed rules on your own data; open a lead to see every point."
      actions={state === "ready" && <>
        {canManage && <button type="button" className="primary-button" aria-expanded={panel === "add"} onClick={() => setPanel(panel === "add" ? null : "add")}><Plus size={16} aria-hidden="true" />Add lead</button>}
        {canManage && <button type="button" className="secondary-button" aria-expanded={panel === "import"} onClick={() => setPanel(panel === "import" ? null : "import")}><FileUp size={16} aria-hidden="true" />Import CSV</button>}
        <a className="secondary-button" href="/agents/lead_manager"><Bot size={16} aria-hidden="true" />Ask Lead agent</a>
      </>} />
    <StateNotice state={state} subject="leads" title="Leads" denied="Your role cannot see leads." />
    {panel === "add" && <AddLead onDone={() => setPanel(null)} />}
    {panel === "import" && <ImportLeads />}
    {list && leads.length === 0 && <div className="panel"><EmptyState icon={Target} title="No leads yet">Add someone who called, visited or sent a message, and follow them up from here.</EmptyState></div>}
    {list && leads.length > 0 && <>
      <div className="filters lead-filters">
        <label className="search-field"><span className="sr-only">Search leads</span><input type="search" placeholder="Search leads" value={query} onChange={event => setQuery(event.target.value)} /></label>
        <label>Score <select value={band} onChange={event => setBand(event.target.value as Band | "all")}>
          <option value="all">All</option>{(Object.keys(BAND_NAMES) as Band[]).map(b => <option key={b} value={b}>{BAND_NAMES[b]}</option>)}
        </select></label>
        <label>Source <select value={source} onChange={event => setSource(event.target.value as LeadSource | "all")}>
          <option value="all">All</option>{LEAD_SOURCES.map(s => <option key={s} value={s}>{SOURCE_NAMES[s]}</option>)}
        </select></label>
      </div>
      {list.truncated && <p className="muted-small">Showing the {leads.length} most recently changed leads.</p>}
      {visible.length === 0
        ? <div className="panel"><EmptyState icon={SearchX} title="No matching leads">Try another search or clear the filters.</EmptyState></div>
        : <div className="lead-board" tabIndex={0} role="region" aria-label="Lead pipeline">
            {pipeline(visible).map(column => <section key={column.status} aria-labelledby={`stage-${column.status}`}>
              <h2 id={`stage-${column.status}`}>{STATUS_NAMES[column.status]}<span className="count-pill">{column.leads.length}</span></h2>
              {column.leads.map(lead => <a key={lead.lead_key} className="lead-card" href={`/leads/${lead.lead_key}`}>
                <strong>{lead.name}</strong>
                <BandChip lead={lead} />
                {lead.interest && <span>{lead.interest}</span>}
                <small>{SOURCE_NAMES[lead.source]} · {phoneText(lead)}</small>
                {lead.expected_value_bdt !== null && <small>Worth about {taka(lead.expected_value_bdt)}</small>}
                {lead.next_follow_up_on && <small>Follow up {lead.next_follow_up_on}</small>}
              </a>)}
            </section>)}
          </div>}
    </>}
  </AppShell>;
}

function AddLead({ onDone }: { onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const router = useRouter();
  const toast = useToast();

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = Object.fromEntries(new FormData(event.currentTarget)) as Record<string, string>;
    setBusy(true); setError("");
    const result = await send("/api/bff/leads", "POST", { ...form, expected_value_bdt: form.expected_value_bdt ? Number(form.expected_value_bdt) : null });
    setBusy(false);
    if (!result.ok) { setError(problem(result)); return; }
    toast({ title: "Lead added", description: form.name });
    onDone();
    router.refresh();
  }

  return <form className="panel profile-form" onSubmit={save} aria-label="Add a lead">
    <h2>Add a lead</h2>
    <div className="profile-row">
      <label className="profile-field"><span>Name</span><input name="name" type="text" required minLength={2} maxLength={120} /></label>
      <label className="profile-field"><span>Phone</span><input name="phone" type="tel" maxLength={30} placeholder="01712345678" /></label>
      <label className="profile-field"><span>Where from</span><select name="source" defaultValue="walk_in">{LEAD_SOURCES.filter(s => s !== "widget" && s !== "import").map(s => <option key={s} value={s}>{SOURCE_NAMES[s]}</option>)}</select></label>
    </div>
    <div className="profile-row">
      <label className="profile-field"><span>Interested in</span><input name="interest" type="text" maxLength={200} placeholder="Black T-Shirt, size L" /></label>
      <label className="profile-field"><span>Expected value (BDT)</span><input name="expected_value_bdt" type="number" min={0} max={100000000} step={1} /></label>
      <label className="profile-field"><span>Customer code, if they bought before</span><input name="customer_key" type="text" maxLength={120} placeholder="CUST-001" /></label>
    </div>
    {error && <p className="proposal-error" role="alert">{error}</p>}
    <div className="page-actions"><button type="submit" className="primary-button" disabled={busy}>{busy ? "Saving…" : "Save lead"}</button></div>
  </form>;
}

function ImportLeads() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState<{ created: number; skipped: number; errors: string[] } | null>(null);
  const router = useRouter();

  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true); setError(""); setDone(null);
    const result = await send("/api/bff/leads/import", "POST", form);
    setBusy(false);
    if (!result.ok) { setError(problem(result)); return; }
    setDone(result.payload as unknown as { created: number; skipped: number; errors: string[] });
    router.refresh();
  }

  return <form className="panel profile-form" onSubmit={upload} aria-label="Import leads from CSV">
    <h2>Import leads from CSV</h2>
    <p className="muted-small">First line: <code>name,phone,interest,expected_value_bdt,customer_key</code>. Only <code>name</code> is required. If any row has a mistake, nothing is imported.</p>
    <label className="file-field">CSV file, up to 500 leads<input type="file" name="file" accept=".csv,text/csv" required /></label>
    {error && <p className="proposal-error" role="alert">{error}</p>}
    {done && <div role="status"><p>{done.created} added, {done.skipped} skipped.</p>{done.errors.length > 0 && <ul className="preview-errors">{done.errors.map(line => <li key={line}>{line}</li>)}</ul>}</div>}
    <div className="page-actions"><button type="submit" className="primary-button" disabled={busy}>{busy ? "Checking…" : "Import leads"}</button></div>
  </form>;
}

const problem = (result: SendResult) => detail(result.payload, "Check the details and try again.");

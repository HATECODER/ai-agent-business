"use client";

import { useState } from "react";

import type { AgentProposal, ProposalAction, WorkflowRule, WorkflowRunReply } from "@/lib/agent-types";
import { Play, Power, Save, Workflow } from "lucide-react";

import { accountFor } from "@/lib/ui-prefs";
import { AppShell } from "./shell/AppShell";
import { StateNotice } from "./ui/Notice";
import { PageHeader } from "./ui/PageHeader";
import { useToast } from "./ui/Toast";
import { ProposalCard } from "./ProposalCard";

interface Props {
  workspaceName: string;
  roleLabel: string;
  state: "configuration" | "signed_out" | "denied" | "unavailable" | "ready";
  rules: WorkflowRule[];
  canManage: boolean;
  approvable: ProposalAction[];
}

const RESULT_LABELS: Record<string, string> = {
  proposed: "Proposals ready", nothing_to_do: "Nothing to do", skipped: "Skipped", error: "Error",
};

function when(value: string | null): string {
  return value ? new Date(value).toLocaleString("en-BD", { timeZone: "Asia/Dhaka" }) : "Never";
}

export function WorkflowsBoard({ workspaceName, roleLabel, state, rules: initial, canManage, approvable }: Props) {
  const [rules, setRules] = useState(initial);
  const [values, setValues] = useState<Record<string, string>>(
    Object.fromEntries(initial.filter(r => r.param_name).map(r => [r.rule_type, String(r.params[r.param_name as string])])),
  );
  const [busy, setBusy] = useState("");
  const [notice, setNotice] = useState<{ tone: "info" | "error"; text: string } | null>(null);
  const [run, setRun] = useState<WorkflowRunReply | null>(null);
  const toast = useToast();

  async function save(rule: WorkflowRule, enabled: boolean) {
    setBusy(rule.rule_type); setNotice(null);
    const params: Record<string, number> = {};
    if (rule.param_name) {
      const value = Number(values[rule.rule_type]);
      if (!Number.isInteger(value) || value < (rule.param_min ?? 0) || value > (rule.param_max ?? 365)) {
        setNotice({ tone: "error", text: `${rule.param_label}: enter ${rule.param_min}–${rule.param_max}.` });
        setBusy(""); return;
      }
      params[rule.param_name] = value;
    }
    try {
      const response = await fetch(`/api/bff/workflows/${rule.rule_type}`, {
        method: "PUT", credentials: "same-origin", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled, params }),
      });
      const payload = await response.json() as WorkflowRule | { detail?: unknown };
      if (!response.ok || !("rule_type" in payload)) {
        setNotice({ tone: "error", text: "detail" in payload && typeof payload.detail === "string" ? payload.detail : "Save failed." });
        return;
      }
      setRules(list => list.map(item => item.rule_type === payload.rule_type ? payload : item));
      toast({ title: `${payload.name} is ${payload.enabled ? "on" : "off"}`, description: payload.enabled ? "It runs when you press Run now." : undefined });
    } catch { setNotice({ tone: "error", text: "Save failed." }); } finally { setBusy(""); }
  }

  async function runNow() {
    setBusy("run"); setNotice(null); setRun(null);
    try {
      const response = await fetch("/api/bff/workflows/run", { method: "POST", credentials: "same-origin" });
      const payload = await response.json() as WorkflowRunReply | { detail?: unknown };
      if (!response.ok || !("results" in payload)) {
        setNotice({ tone: "error", text: "detail" in payload && typeof payload.detail === "string" ? payload.detail : "Run failed." });
        return;
      }
      setRun(payload);
      const summary = new Map(payload.results.map(r => [r.rule_type, r.message]));
      const now = new Date().toISOString();
      setRules(list => list.map(item => summary.has(item.rule_type) ? { ...item, last_run_at: now, last_run_summary: summary.get(item.rule_type) ?? null } : item));
      if (payload.results.length === 0) setNotice({ tone: "info", text: "No rules are switched on yet." });
    } catch { setNotice({ tone: "error", text: "Run failed." }); } finally { setBusy(""); }
  }

  const enabledCount = rules.filter(r => r.enabled).length;

  return <AppShell active="workflows" workspaceName={workspaceName} roleLabel={roleLabel} account={accountFor(state)}>
      <PageHeader icon={Workflow} eyebrow="Automation with approval" title="Workflows"
        description={<>Switch on ready-made routines, then press <strong>Run now</strong>. BizPilot checks today&apos;s data and prepares tasks and drafts for you to approve. Nothing runs on its own and nothing is ever sent.</>}
        actions={state === "ready" && canManage ? <button type="button" className="primary-button" disabled={busy !== "" || enabledCount === 0} onClick={runNow}>
          <Play size={16} aria-hidden="true" />{busy === "run" ? "Running…" : `Run now (${enabledCount} on)`}
        </button> : undefined} />
      <StateNotice state={state} subject="workflows" title="Workflows" denied="Your role cannot view workflows." />
      {state === "ready" && <>
        {!canManage && <p className="notice info">Only an owner, admin or operations manager can change or run workflows.</p>}
        {notice && <p className={`notice ${notice.tone}`} role="status">{notice.text}</p>}
        <div className="workflow-grid">
          {rules.map(rule => <article key={rule.rule_type} className={`panel workflow-card ${rule.enabled ? "on" : ""}`}>
            <div className="agent-card-top">
              <span className={`status-pill ${rule.enabled ? "live" : ""}`}>{rule.enabled ? "On" : "Off"}</span>
              <span className="answer-meta">{rule.produces}</span>
            </div>
            <h2>{rule.name}</h2>
            <p>{rule.description}</p>
            {rule.param_name && <label className="profile-field"><span>{rule.param_label}</span>
              <input type="number" min={rule.param_min ?? 0} max={rule.param_max ?? 365} value={values[rule.rule_type] ?? ""}
                disabled={!canManage || busy !== ""} onChange={e => setValues(v => ({ ...v, [rule.rule_type]: e.target.value }))} />
            </label>}
            <p className="answer-meta">Last run: {when(rule.last_run_at)}{rule.last_run_summary ? ` · ${rule.last_run_summary}` : ""}</p>
            {canManage && <div className="proposal-actions">
              {rule.enabled
                ? <>
                    <button type="button" className="secondary-button" disabled={busy !== ""} onClick={() => save(rule, false)}><Power size={16} aria-hidden="true" />Switch off</button>
                    {rule.param_name && <button type="button" className="secondary-button" disabled={busy !== ""} onClick={() => save(rule, true)}><Save size={16} aria-hidden="true" />Save setting</button>}
                  </>
                : <button type="button" className="primary-button" disabled={busy !== ""} onClick={() => save(rule, true)}><Power size={16} aria-hidden="true" />Switch on</button>}
            </div>}
          </article>)}
        </div>
        {run && run.results.length > 0 && <section className="panel workflow-run">
          <h2>Run results</h2>
          <ul className="workflow-results">
            {run.results.map(result => <li key={result.rule_type}><strong>{result.name}</strong> · <span className={`status-pill ${result.status === "proposed" ? "live" : ""}`}>{RESULT_LABELS[result.status]}</span><br />{result.message}</li>)}
          </ul>
          {run.proposals.map((proposal: AgentProposal) => <ProposalCard key={proposal.id} initial={proposal} canApprove={approvable.includes(proposal.action_type)} />)}
        </section>}
      </>}
  </AppShell>;
}

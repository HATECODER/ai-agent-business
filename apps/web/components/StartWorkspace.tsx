"use client";

import { ArrowRight, Mail, ShoppingBag, Store } from "lucide-react";
import { FormEvent, useEffect, useRef, useState } from "react";

import { ROLE_LABELS, type WorkspaceChoice } from "@/lib/workspaces";
import { PublicFrame } from "./ui/PublicFrame";

interface Props {
  workspaces: WorkspaceChoice[];
  activeId: string;
  chosen: boolean;
  email: string;
  /** The page to open after choosing, already checked by safeNext. */
  next: string;
}

async function postJson(path: string, body: unknown): Promise<{ ok: boolean; detail: string }> {
  try {
    const response = await fetch(path, { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const payload = (await response.json()) as { detail?: unknown };
    return { ok: response.ok, detail: typeof payload.detail === "string" ? payload.detail : "Something went wrong. Try again." };
  } catch {
    return { ok: false, detail: "Could not reach BizPilot. Try again." };
  }
}

/** After sign-in: open one of your workspaces, or create your own business. */
export function StartWorkspace({ workspaces, activeId, chosen, email, next }: Props) {
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  // A login with exactly one workspace and no choice yet opens it straight away.
  const only = !chosen && workspaces.length === 1 ? workspaces[0] : null;
  const autoOpened = useRef(false);

  async function open(workspaceId: string) {
    setBusy(true); setError("");
    const result = await postJson("/api/bff/workspaces/select", { workspace_id: workspaceId });
    if (result.ok) { window.location.assign(next); return; }
    setError(result.detail); setBusy(false);
  }

  useEffect(() => {
    if (!only || autoOpened.current) return;
    autoOpened.current = true;
    void open(only.workspace_id);
    // Runs once, for the single workspace.
  }, []);

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true); setError("");
    const result = await postJson("/api/bff/workspaces", { name });
    if (result.ok) { window.location.assign("/profile"); return; }
    setError(result.detail); setBusy(false);
  }

  return <PublicFrame>
    <section className="panel pay-card">
      <span className="eyebrow">BizPilot</span>
      <h1>{only && busy ? `Opening ${only.workspace_name}…` : workspaces.length ? "Choose a workspace" : "Welcome to BizPilot"}</h1>
      {email && <p className="answer-meta">Signed in as {email}. <a href="/auth/logout">Sign out</a></p>}
      {workspaces.length > 0 && <ul className="claim-list" aria-label="Your workspaces">
        {workspaces.map(workspace => <li key={workspace.workspace_id} className="claim-row workspace-choice">
          <span className="avatar" aria-hidden="true">{workspace.workspace_name.slice(0, 2).toUpperCase()}</span>
          <span className="workspace-text"><strong>{workspace.workspace_name}</strong><small>{ROLE_LABELS[workspace.role] ?? workspace.role}{chosen && workspace.workspace_id === activeId ? " · open now" : ""}</small></span>
          <button type="button" className="primary-button small" disabled={busy} onClick={() => open(workspace.workspace_id)} aria-label={`Open ${workspace.workspace_name}`}>Open<ArrowRight size={16} aria-hidden="true" /></button>
        </li>)}
      </ul>}
      {workspaces.length === 0 && <>
        <p>You are not part of a business yet.</p>
        <ul className="start-paths" aria-label="Ways to start">
          <li><Store size={18} aria-hidden="true" /><span><strong>Own a shop?</strong> Create your business below. You become its owner.</span></li>
          <li><Mail size={18} aria-hidden="true" /><span><strong>Work at a shop?</strong> Open the invitation link your shop owner sent you, while signed in as {email || "this login"}.</span></li>
          <li><ShoppingBag size={18} aria-hidden="true" /><span><strong>Buying from a shop?</strong> You don’t need a business. <a href="/my">Go to your customer area</a>.</span></li>
        </ul>
      </>}
    </section>
    <form className="panel pay-card" onSubmit={create} aria-label="Create your business">
      <h2>Create your business</h2>
      <p className="answer-meta">You become its owner. It starts empty, in Bangladesh time (Asia/Dhaka) and taka. Each login can create one business.</p>
      <label>Business name<input value={name} minLength={2} maxLength={80} required onChange={event => setName(event.target.value)} placeholder="e.g. Nupur Fashion House" /></label>
      <button type="submit" className="primary-button" disabled={busy || name.trim().length < 2}>{busy ? "Working…" : "Create business"}</button>
    </form>
    {error && <p className="notice error" role="alert">{error}</p>}
  </PublicFrame>;
}

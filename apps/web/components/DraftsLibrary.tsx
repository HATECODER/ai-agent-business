"use client";

import { useState } from "react";

import type { Draft, DraftKind } from "@/lib/agent-types";
import { DRAFT_KIND_LABELS } from "@/lib/agent-types";
import { whatsappUrl } from "@/lib/pay";
import { AppSidebar } from "./AppSidebar";

interface Props {
  workspaceName: string;
  roleLabel: string;
  state: "configuration" | "signed_out" | "denied" | "unavailable" | "ready";
  drafts: Draft[];
  canArchive: boolean;
}

export function DraftsLibrary({ workspaceName, roleLabel, state, drafts, canArchive }: Props) {
  const [items, setItems] = useState(drafts);
  const [kind, setKind] = useState<DraftKind | "all">("all");
  const [showArchived, setShowArchived] = useState(false);
  const [notice, setNotice] = useState("");

  const visible = items.filter(d => (kind === "all" || d.kind === kind) && (showArchived || d.status === "draft"));
  const kinds = Array.from(new Set(items.map(d => d.kind)));

  async function copy(draft: Draft) {
    try { await navigator.clipboard.writeText(draft.body); setNotice(`Copied “${draft.title}”. Paste it where you publish.`); }
    catch { setNotice("Copy failed. Select the text and copy it manually."); }
  }

  async function archive(draft: Draft) {
    setNotice("");
    try {
      const response = await fetch(`/api/bff/drafts/${draft.id}/archive`, { method: "POST", credentials: "same-origin" });
      const payload = await response.json() as Draft | { detail?: string };
      if (!response.ok || !("status" in payload)) { setNotice("detail" in payload && payload.detail ? payload.detail : "Archive failed."); return; }
      setItems(list => list.map(item => item.id === payload.id ? payload : item));
    } catch { setNotice("Archive failed."); }
  }

  return <div className="app-shell">
    <AppSidebar active="drafts" workspaceName={workspaceName} roleLabel={roleLabel} />
    <main className="main-content">
      <header className="page-header">
        <div>
          <span className="eyebrow">Approved drafts</span>
          <h1>Drafts library</h1>
          <p>Posts, campaigns, messages and copy your agents wrote and you approved. BizPilot never publishes or sends them: copy and post them yourself.</p>
        </div>
      </header>
      {state === "signed_out" && <section className="notice warning"><strong>Sign in required</strong><span><a href="/auth/login">Sign in</a> to see your drafts.</span></section>}
      {state === "denied" && <section className="notice warning"><strong>Access denied</strong><span>Your role cannot view drafts. <a href="/start">Choose another workspace</a></span></section>}
      {(state === "unavailable" || state === "configuration") && <section className="notice error"><strong>Drafts unavailable</strong><span>Try again in a minute.</span></section>}
      {state === "ready" && <>
        <div className="draft-filters">
          <label>Type <select value={kind} onChange={e => setKind(e.target.value as DraftKind | "all")}>
            <option value="all">All</option>
            {kinds.map(k => <option key={k} value={k}>{DRAFT_KIND_LABELS[k]}</option>)}
          </select></label>
          <label className="check-filter"><input type="checkbox" checked={showArchived} onChange={e => setShowArchived(e.target.checked)} /> Show archived</label>
        </div>
        {notice && <p className="notice info" role="status">{notice}</p>}
        {visible.length === 0 && <div className="panel empty-state"><h3>No drafts yet</h3><p>Ask the Social Media, Content or Campaign agent to write something, then approve it.</p><a className="primary-button" href="/agents">Open agents</a></div>}
        <div className="draft-grid">
          {visible.map(draft => <article key={draft.id} className={`draft-card panel ${draft.status}`}>
            <div className="agent-card-top"><span className="status-pill drafting">{DRAFT_KIND_LABELS[draft.kind]}</span>{draft.status === "archived" && <span className="status-pill">Archived</span>}</div>
            <h2>{draft.title}</h2>
            <p className="answer-meta">{draft.channel ? `${draft.channel} · ` : ""}{new Date(draft.created_at).toLocaleString("en-BD", { timeZone: "Asia/Dhaka" })}</p>
            <pre className="proposal-body">{draft.body}</pre>
            <div className="proposal-actions">
              <button type="button" className="primary-button" onClick={() => copy(draft)}>Copy text</button>
              {draft.kind === "message" && <a className="secondary-button" href={whatsappUrl(draft.body)} target="_blank" rel="noopener noreferrer">Open in WhatsApp</a>}
              {canArchive && draft.status === "draft" && <button type="button" className="secondary-button" onClick={() => archive(draft)}>Archive</button>}
            </div>
          </article>)}
        </div>
      </>}
    </main>
  </div>;
}

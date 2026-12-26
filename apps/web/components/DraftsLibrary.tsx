"use client";

import { useState } from "react";

import type { Draft, DraftKind } from "@/lib/agent-types";
import { DRAFT_KIND_LABELS } from "@/lib/agent-types";
import { whatsappUrl } from "@/lib/pay";
import { Copy, Archive, FileText, MessageCircle } from "lucide-react";

import { accountFor } from "@/lib/ui-prefs";
import { AppShell } from "./shell/AppShell";
import { StateNotice } from "./ui/Notice";
import { PageHeader } from "./ui/PageHeader";
import { EmptyState } from "./ui/EmptyState";
import { useToast } from "./ui/Toast";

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
  const toast = useToast();

  const visible = items.filter(d => (kind === "all" || d.kind === kind) && (showArchived || d.status === "draft"));
  const kinds = Array.from(new Set(items.map(d => d.kind)));

  async function copy(draft: Draft) {
    try { await navigator.clipboard.writeText(draft.body); toast({ title: "Copied to clipboard", description: `“${draft.title}”: paste it where you publish.` }); }
    catch { setNotice("Copy failed. Select the text and copy it manually."); }
  }

  async function archive(draft: Draft) {
    setNotice("");
    try {
      const response = await fetch(`/api/bff/drafts/${draft.id}/archive`, { method: "POST", credentials: "same-origin" });
      const payload = await response.json() as Draft | { detail?: string };
      if (!response.ok || !("status" in payload)) { setNotice("detail" in payload && payload.detail ? payload.detail : "Archive failed."); return; }
      setItems(list => list.map(item => item.id === payload.id ? payload : item));
      toast({ tone: "info", title: "Draft archived", description: payload.title });
    } catch { setNotice("Archive failed."); }
  }

  return <AppShell active="drafts" workspaceName={workspaceName} roleLabel={roleLabel} account={accountFor(state)}>
      <PageHeader icon={FileText} eyebrow="Approved drafts" title="Drafts library"
        description="Posts, campaigns, messages and copy your agents wrote and you approved. BizPilot never publishes or sends them: copy and post them yourself." />
      <StateNotice state={state} subject="your drafts" title="Drafts" denied="Your role cannot view drafts." />
      {state === "ready" && <>
        <div className="draft-filters">
          <label>Type <select value={kind} onChange={e => setKind(e.target.value as DraftKind | "all")}>
            <option value="all">All</option>
            {kinds.map(k => <option key={k} value={k}>{DRAFT_KIND_LABELS[k]}</option>)}
          </select></label>
          <label className="check-filter"><input type="checkbox" checked={showArchived} onChange={e => setShowArchived(e.target.checked)} /> Show archived</label>
        </div>
        {notice && <p className="notice error" role="alert">{notice}</p>}
        {visible.length === 0 && <div className="panel"><EmptyState icon={FileText} title="No drafts yet" action={<a className="primary-button" href="/agents">Open agents</a>}>Ask the Social Media, Content or Campaign agent to write something, then approve it.</EmptyState></div>}
        <div className="draft-grid">
          {visible.map(draft => <article key={draft.id} className={`draft-card panel ${draft.status}`}>
            <div className="agent-card-top"><span className="status-pill drafting">{DRAFT_KIND_LABELS[draft.kind]}</span>{draft.status === "archived" && <span className="status-pill">Archived</span>}</div>
            <h2>{draft.title}</h2>
            <p className="answer-meta">{draft.channel ? `${draft.channel} · ` : ""}{new Date(draft.created_at).toLocaleString("en-BD", { timeZone: "Asia/Dhaka" })}</p>
            <pre className="proposal-body">{draft.body}</pre>
            <div className="proposal-actions">
              <button type="button" className="primary-button" onClick={() => copy(draft)}><Copy size={16} aria-hidden="true" />Copy text</button>
              {(draft.kind === "message" || draft.kind === "follow_up") && <a className="secondary-button" href={whatsappUrl(draft.body)} target="_blank" rel="noopener noreferrer"><MessageCircle size={16} aria-hidden="true" />Open in WhatsApp</a>}
              {canArchive && draft.status === "draft" && <button type="button" className="secondary-button" onClick={() => archive(draft)}><Archive size={16} aria-hidden="true" />Archive</button>}
            </div>
          </article>)}
        </div>
      </>}
  </AppShell>;
}

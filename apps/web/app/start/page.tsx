import { Lock, ShieldCheck, Wallet } from "lucide-react";
import type { Metadata } from "next";

import { StartWorkspace } from "@/components/StartWorkspace";
import { loadStart } from "@/lib/bff";
import { PublicFrame } from "@/components/ui/PublicFrame";
import { safeNext } from "@/lib/workspace-route";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Choose a workspace · BizPilot", robots: { index: false, follow: false } };

export default async function StartPage({ searchParams }: { searchParams: Promise<{ next?: string | string[] }> }) {
  const { next } = await searchParams;
  const result = await loadStart();
  if (result.state === "signed_out") {
    return <PublicFrame><section className="panel pay-card">
      <span className="eyebrow">Welcome</span>
      <h1>Run your shop with an AI team</h1>
      <p>Agents that read your stock, sales and invoices in English, বাংলা or Banglish, and ask before they change anything.</p>
      <ul className="welcome-points">
        <li><ShieldCheck size={16} aria-hidden="true" />Every change waits for your approval</li>
        <li><Lock size={16} aria-hidden="true" />Your data stays in your own workspace</li>
        <li><Wallet size={16} aria-hidden="true" />BizPilot never moves your money</li>
      </ul>
      <div className="start-actions">
        <a className="primary-button" href="/auth/login?screen_hint=signup&amp;returnTo=/start">Create an account</a>
        <a className="secondary-button" href="/auth/login?returnTo=/start">Sign in</a>
      </div>
    </section></PublicFrame>;
  }
  if (result.state !== "ready") {
    return <PublicFrame><section className="panel pay-card">
      <h1>Workspaces unavailable</h1><p>Try again in a minute.</p>
    </section></PublicFrame>;
  }
  return <StartWorkspace workspaces={result.workspaces} activeId={result.active.id} chosen={result.chosen} email={result.email} next={safeNext(next)} />;
}

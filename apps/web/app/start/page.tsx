import type { Metadata } from "next";

import { StartWorkspace } from "@/components/StartWorkspace";
import { loadStart } from "@/lib/bff";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Choose a workspace · BizPilot", robots: { index: false, follow: false } };

export default async function StartPage() {
  const result = await loadStart();
  if (result.state === "signed_out") {
    return <main className="pay-page"><section className="panel pay-card">
      <h1>BizPilot</h1>
      <p>Run your shop with AI agents that ask before they act.</p>
      <a className="primary-button" href="/auth/login?returnTo=/start">Sign in</a>
      <a className="secondary-button" href="/auth/login?screen_hint=signup&amp;returnTo=/start">Create an account</a>
    </section></main>;
  }
  if (result.state !== "ready") {
    return <main className="pay-page"><section className="panel pay-card">
      <h1>Workspaces unavailable</h1><p>Try again in a minute.</p>
    </section></main>;
  }
  return <StartWorkspace workspaces={result.workspaces} activeId={result.active.id} chosen={result.chosen} email={result.email} />;
}

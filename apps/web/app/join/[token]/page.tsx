import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { JoinInvite } from "@/components/JoinInvite";
import { loadStart } from "@/lib/bff";
import { INVITE_TOKEN_PATTERN } from "@/lib/workspaces";

export const dynamic = "force-dynamic";
export const metadata: Metadata = {
  title: "Join a workspace · BizPilot",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

/** Invitation link: sign in (or sign up) with the invited email, then accept. */
export default async function JoinPage({ params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  if (!INVITE_TOKEN_PATTERN.test(token)) notFound();
  const result = await loadStart();
  const returnTo = encodeURIComponent(`/join/${token}`);
  if (result.state === "signed_out") {
    return <main className="pay-page"><section className="panel pay-card">
      <h1>Join a workspace</h1>
      <p>Sign in or create an account with the email address the invitation was sent to.</p>
      <a className="primary-button" href={`/auth/login?returnTo=${returnTo}`}>Sign in</a>
      <a className="secondary-button" href={`/auth/login?screen_hint=signup&returnTo=${returnTo}`}>Create an account</a>
    </section></main>;
  }
  if (result.state !== "ready") {
    return <main className="pay-page"><section className="panel pay-card"><h1>Unavailable</h1><p>Try again in a minute.</p></section></main>;
  }
  return <main className="pay-page"><JoinInvite token={token} email={result.email} /></main>;
}

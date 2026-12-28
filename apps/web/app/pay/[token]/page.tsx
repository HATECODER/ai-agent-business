import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { PayPage } from "@/components/PayPage";
import { SaveToAccount } from "@/components/customer/SaveToAccount";
import { customerSignedIn, loadPublicInvoice } from "@/lib/bff";
import { PAY_TOKEN_PATTERN } from "@/lib/pay";
import { PublicFrame } from "@/components/ui/PublicFrame";

export const dynamic = "force-dynamic";

async function saveBox(kind: "quote" | "pay", token: string) {
  const signedIn = await customerSignedIn();
  return signedIn === null ? null : <SaveToAccount kind={kind} token={token} signedIn={signedIn} />;
}
export const metadata: Metadata = {
  title: "Pay your invoice",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

/** Public pay page: opened from a pay link, no login. Shows the bill and how to pay the shop. */
export default async function PayLinkPage({ params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  if (!PAY_TOKEN_PATTERN.test(token)) notFound();
  const result = await loadPublicInvoice(token);
  if (result.state === "not_found") {
    return <PublicFrame brand={false}><section className="panel pay-card">
      <h1>Link not valid · লিংকটি সঠিক নয়</h1>
      <p>This payment link is not valid or has expired. Please ask the shop for a new one.</p>
      <p className="bn">এই পেমেন্ট লিংকটি সঠিক নয় বা মেয়াদ শেষ। দোকান থেকে নতুন লিংক চেয়ে নিন।</p>
    </section></PublicFrame>;
  }
  if (result.state !== "ready") {
    return <PublicFrame brand={false}><section className="panel pay-card">
      <h1>Please try again · আবার চেষ্টা করুন</h1>
      <p>{result.state === "busy" ? "Too many requests. Wait a minute and refresh." : "This page is unavailable right now. Try again in a minute."}</p>
    </section></PublicFrame>;
  }
  return <PayPage token={token} invoice={result.invoice} save={await saveBox("pay", token)} />;
}

import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { QuotePage } from "@/components/QuotePage";
import { PublicFrame } from "@/components/ui/PublicFrame";
import { SaveToAccount } from "@/components/customer/SaveToAccount";
import { customerSignedIn, loadPublicQuotation } from "@/lib/bff";
import { PAY_TOKEN_PATTERN } from "@/lib/pay";

export const dynamic = "force-dynamic";

async function saveBox(kind: "quote" | "pay", token: string) {
  const signedIn = await customerSignedIn();
  return signedIn === null ? null : <SaveToAccount kind={kind} token={token} signedIn={signedIn} />;
}
export const metadata: Metadata = {
  title: "Your quotation",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

/** Public quotation page: opened from the shop's link, no login. */
export default async function QuoteLinkPage({ params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  if (!PAY_TOKEN_PATTERN.test(token)) notFound();
  const result = await loadPublicQuotation(token);
  if (result.state === "ready") return <QuotePage token={token} quote={result.quote} save={await saveBox("quote", token)} />;
  return <PublicFrame brand={false}><section className="panel pay-card">
    {result.state === "not_found" ? <>
      <h1>Link not valid · লিংকটি সঠিক নয়</h1>
      <p>This quotation link is not valid or has expired. Please ask the shop for a new one.</p>
      <p className="bn">এই কোটেশন লিংকটি সঠিক নয় বা মেয়াদ শেষ। দোকান থেকে নতুন লিংক চেয়ে নিন।</p>
    </> : <>
      <h1>Please try again · আবার চেষ্টা করুন</h1>
      <p>{result.state === "busy" ? "Too many requests. Wait a minute and refresh." : "This page is unavailable right now. Try again in a minute."}</p>
    </>}
  </section></PublicFrame>;
}

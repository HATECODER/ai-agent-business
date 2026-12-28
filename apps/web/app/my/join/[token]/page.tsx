import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { CustomerFrame, CustomerNotice } from "@/components/customer/CustomerFrame";
import { CustomerJoin } from "@/components/customer/CustomerJoin";
import { loadMyShops } from "@/lib/bff";
import { LINK_TOKEN_PATTERN } from "@/lib/customer-area";

export const dynamic = "force-dynamic";
export const metadata: Metadata = {
  title: "Customer invitation · BizPilot",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

/** A shop's customer invitation: sign in (or sign up), then accept. */
export default async function CustomerJoinPage({ params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  if (!LINK_TOKEN_PATTERN.test(token)) notFound();
  const result = await loadMyShops();
  if (result.state !== "ready") return <CustomerNotice state={result.state} returnTo={`/my/join/${token}`} />;
  return <CustomerFrame email={result.email} hasWorkspace={result.hasWorkspace}><CustomerJoin token={token} email={result.email} /></CustomerFrame>;
}

import type { Metadata } from "next";

import { CustomerHome } from "@/components/customer/CustomerHome";
import { CustomerNotice } from "@/components/customer/CustomerFrame";
import { loadMyShops } from "@/lib/bff";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Your shops · BizPilot", robots: { index: false, follow: false } };

/** The customer area: shops this login buys from. A customer is never a member of a workspace. */
export default async function MyPage() {
  const result = await loadMyShops();
  if (result.state !== "ready") return <CustomerNotice state={result.state} />;
  return <CustomerHome email={result.email} shops={result.shops} hasWorkspace={result.hasWorkspace} />;
}

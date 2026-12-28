import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { CustomerNotice } from "@/components/customer/CustomerFrame";
import { PayPage } from "@/components/PayPage";
import { loadMyDocument } from "@/lib/bff";
import { DOC_KEY_PATTERN, isShopId } from "@/lib/customer-area";
import type { PublicInvoice } from "@/lib/pay";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Your bill · BizPilot", robots: { index: false, follow: false } };

/** A bill opened from the customer area: the same page as the shop's pay link, reported as this login. */
export default async function MyBillPage({ params }: { params: Promise<{ shopId: string; orderKey: string }> }) {
  const { shopId, orderKey } = await params;
  if (!isShopId(shopId) || !DOC_KEY_PATTERN.test(orderKey)) notFound();
  const result = await loadMyDocument<PublicInvoice>(shopId, "invoices", orderKey);
  if (result.state === "not_found") notFound();
  if (result.state !== "ready") return <CustomerNotice state={result.state} returnTo={`/my/${shopId}/pay/${orderKey}`} />;
  return <PayPage token="" invoice={result.document} submitPath={`/api/my/shops/${shopId}/invoices/${encodeURIComponent(orderKey)}/claim`}
    save={<a className="customer-back" href={`/my/${shopId}`}>← Back to your orders</a>} />;
}

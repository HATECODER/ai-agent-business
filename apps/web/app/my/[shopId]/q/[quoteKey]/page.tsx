import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { CustomerNotice } from "@/components/customer/CustomerFrame";
import { QuotePage } from "@/components/QuotePage";
import { loadMyDocument } from "@/lib/bff";
import { DOC_KEY_PATTERN, isShopId } from "@/lib/customer-area";
import type { PublicQuotation } from "@/lib/quotations";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Your quotation · BizPilot", robots: { index: false, follow: false } };

/** A quotation opened from the customer area: the same page as the shop's link, accepted as this login. */
export default async function MyQuotationPage({ params }: { params: Promise<{ shopId: string; quoteKey: string }> }) {
  const { shopId, quoteKey } = await params;
  if (!isShopId(shopId) || !DOC_KEY_PATTERN.test(quoteKey)) notFound();
  const result = await loadMyDocument<PublicQuotation>(shopId, "quotations", quoteKey);
  if (result.state === "not_found") notFound();
  if (result.state !== "ready") return <CustomerNotice state={result.state} returnTo={`/my/${shopId}/q/${quoteKey}`} />;
  return <QuotePage token="" quote={result.document} submitPath={`/api/my/shops/${shopId}/quotations/${encodeURIComponent(quoteKey)}/accept`}
    save={<a className="customer-back" href={`/my/${shopId}`}>← Back to your orders</a>} />;
}

import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { QuotationSheet } from "@/components/QuotationSheet";
import { loadPage } from "@/lib/bff";
import { QUOTE_KEY_PATTERN, type Quotation } from "@/lib/quotations";

export const metadata: Metadata = { title: "Quotation · BizPilot" };

export const dynamic = "force-dynamic";

export default async function QuotationPage({ params }: { params: Promise<{ quoteKey: string }> }) {
  const { quoteKey } = await params;
  if (!QUOTE_KEY_PATTERN.test(quoteKey)) notFound();
  const result = await loadPage<Quotation>(`/api/v1/quotations/${quoteKey}`);
  if (result.state === "not_found") notFound();
  const ready = result.state === "ready";
  return <QuotationSheet
    workspaceName={result.workspaceName}
    roleLabel={ready ? result.workspace.role : "Session unavailable"}
    state={result.state}
    quote={ready ? result.view : null}
    canApprove={ready && result.workspace.permissions.includes("quotes.approve")}
  />;
}

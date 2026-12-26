import type { Metadata } from "next";

import { QuotationForm } from "@/components/QuotationForm";
import { loadPage } from "@/lib/bff";
import { LEAD_KEY_PATTERN } from "@/lib/leads";
import type { CatalogItem } from "@/lib/quotations";

export const metadata: Metadata = { title: "New quotation · BizPilot" };

export const dynamic = "force-dynamic";

type Query = { [key: string]: string | string[] | undefined };

export default async function NewQuotationPage({ searchParams }: { searchParams: Promise<Query> }) {
  const { lead } = await searchParams;
  const result = await loadPage<{ items: CatalogItem[] }>("/api/v1/quotations/catalog");
  const ready = result.state === "ready";
  const permissions = ready ? result.workspace.permissions : [];
  return <QuotationForm
    workspaceName={result.workspaceName}
    roleLabel={ready ? result.workspace.role : "Session unavailable"}
    state={ready && !permissions.includes("leads.log") ? "denied" : result.state}
    items={ready ? result.view.items : []}
    leadKey={typeof lead === "string" && LEAD_KEY_PATTERN.test(lead) ? lead : ""}
    canApprove={permissions.includes("quotes.approve")}
  />;
}

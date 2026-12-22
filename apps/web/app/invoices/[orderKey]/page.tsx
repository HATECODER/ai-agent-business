import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { InvoiceSheet } from "@/components/InvoiceSheet";
import { ORDER_KEY_PATTERN } from "@/lib/agent-types";
import { loadInvoicesWorkspace } from "@/lib/bff";

export const metadata: Metadata = { title: "Invoice · BizPilot" };

export const dynamic = "force-dynamic";

export default async function InvoicePage({ params }: { params: Promise<{ orderKey: string }> }) {
  const { orderKey } = await params;
  if (!ORDER_KEY_PATTERN.test(orderKey)) notFound();
  const result = await loadInvoicesWorkspace(orderKey);
  if (result.state === "not_found") notFound();
  const ready = result.state === "ready";
  return <InvoiceSheet
    workspaceName={result.workspaceName}
    roleLabel={ready ? result.workspace.role : "Session unavailable"}
    state={result.state}
    invoice={ready ? result.invoice : null}
    permissions={ready ? result.workspace.permissions : []}
  />;
}

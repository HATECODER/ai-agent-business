import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { UserRound } from "lucide-react";

import { PortalAccessPanel } from "@/components/customer/PortalAccessPanel";
import { AppShell } from "@/components/shell/AppShell";
import { Timeline } from "@/components/Timeline";
import { StateNotice } from "@/components/ui/Notice";
import { PageHeader } from "@/components/ui/PageHeader";
import { loadPage } from "@/lib/bff";
import { timelineCursor, type CustomerHistory } from "@/lib/leads";
import { accountFor } from "@/lib/ui-prefs";

export const metadata: Metadata = { title: "Customer · BizPilot" };

export const dynamic = "force-dynamic";

type Query = { [key: string]: string | string[] | undefined };

export default async function CustomerPage({ params, searchParams }: { params: Promise<{ customerKey: string }>; searchParams: Promise<Query> }) {
  const { customerKey } = await params;
  if (!/^[A-Za-z0-9_-]{1,120}$/.test(customerKey)) notFound();
  const before = timelineCursor((await searchParams).before);
  const result = await loadPage<CustomerHistory>(`/api/v1/customers/${customerKey}/timeline${before ? `?before=${encodeURIComponent(before)}` : ""}`);
  if (result.state === "not_found") notFound();
  const view = result.state === "ready" ? result.view : null;
  return <AppShell active="leads" workspaceName={result.workspaceName}
    roleLabel={result.state === "ready" ? result.workspace.role : "Session unavailable"} account={accountFor(result.state)}>
    <PageHeader icon={UserRound} eyebrow="Customer" title={view ? view.name : customerKey} back={{ href: "/leads", label: "Leads" }}
      description="Every order, payment, conversation and lead note for this customer, newest first." />
    <StateNotice state={result.state} subject="customers" title="Customer" denied="Your role cannot see customer details." />
    {view && result.state === "ready" && result.workspace.permissions.includes("leads.read") && <PortalAccessPanel target={{ customer_key: customerKey }} canManage={result.workspace.permissions.includes("leads.manage")} />}
    {view && <Timeline page={view.timeline} href={`/customers/${customerKey}`} older={before !== null} />}
  </AppShell>;
}

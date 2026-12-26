import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { LeadSheet } from "@/components/LeadSheet";
import { loadPage } from "@/lib/bff";
import { LEAD_KEY_PATTERN, timelineCursor, type LeadDetail } from "@/lib/leads";

export const metadata: Metadata = { title: "Lead · BizPilot" };

export const dynamic = "force-dynamic";

type Query = { [key: string]: string | string[] | undefined };

export default async function LeadPage({ params, searchParams }: { params: Promise<{ leadKey: string }>; searchParams: Promise<Query> }) {
  const { leadKey } = await params;
  if (!LEAD_KEY_PATTERN.test(leadKey)) notFound();
  const before = timelineCursor((await searchParams).before);
  const result = await loadPage<LeadDetail>(`/api/v1/leads/${leadKey}${before ? `?before=${encodeURIComponent(before)}` : ""}`);
  if (result.state === "not_found") notFound();
  const ready = result.state === "ready";
  return <LeadSheet
    workspaceName={result.workspaceName}
    roleLabel={ready ? result.workspace.role : "Session unavailable"}
    state={result.state}
    detail={ready ? result.view : null}
    permissions={ready ? result.workspace.permissions : []}
    older={before !== null}
  />;
}

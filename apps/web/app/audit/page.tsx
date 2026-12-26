import type { Metadata } from "next";
import { AuditTimeline } from "@/components/AuditTimeline";
import { auditCursor } from "@/lib/audit";
import { loadAudit } from "@/lib/bff";

export const metadata: Metadata = { title: "Activity · BizPilot" };

export const dynamic = "force-dynamic";

export default async function AuditPage({ searchParams }: { searchParams: Promise<{ [key: string]: string | string[] | undefined }> }) {
  const before = auditCursor((await searchParams).before);
  const result = await loadAudit(before);
  const ready = result.state === "ready";
  return <AuditTimeline
    workspaceName={result.workspaceName}
    roleLabel={ready ? result.workspace.role : "Session unavailable"}
    state={result.state}
    page={ready ? result.page : null}
    older={before !== null}
  />;
}

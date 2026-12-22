import type { Metadata } from "next";
import { DraftsLibrary } from "@/components/DraftsLibrary";
import { loadDraftsWorkspace } from "@/lib/bff";

export const metadata: Metadata = { title: "Drafts · BizPilot" };

export const dynamic = "force-dynamic";

export default async function DraftsPage() {
  const result = await loadDraftsWorkspace();
  const ready = result.state === "ready";
  return <DraftsLibrary
    workspaceName={result.workspaceName}
    roleLabel={ready ? result.workspace.role : "Session unavailable"}
    state={result.state}
    drafts={ready ? result.drafts : []}
    canArchive={ready && result.workspace.permissions.includes("campaigns.draft")}
  />;
}

import type { Metadata } from "next";
import { MembersBoard } from "@/components/MembersBoard";
import { loadMembersWorkspace } from "@/lib/bff";

export const metadata: Metadata = { title: "Members · BizPilot" };

export const dynamic = "force-dynamic";

export default async function MembersPage() {
  const result = await loadMembersWorkspace();
  const ready = result.state === "ready";
  return <MembersBoard
    workspaceName={result.workspaceName}
    roleLabel={ready ? result.workspace.role : "Session unavailable"}
    state={result.state}
    view={ready ? result.view : null}
  />;
}

import type { Metadata } from "next";

import { InboxBoard } from "@/components/InboxBoard";
import { loadPage } from "@/lib/bff";
import type { InboxView } from "@/lib/inbox";

export const metadata: Metadata = { title: "Inbox · BizPilot" };

export const dynamic = "force-dynamic";

export default async function InboxPage() {
  const result = await loadPage<InboxView>("/api/v1/inbox");
  const ready = result.state === "ready";
  return <InboxBoard
    workspaceName={result.workspaceName}
    roleLabel={ready ? result.workspace.role : "Session unavailable"}
    state={result.state}
    view={ready ? result.view : null}
  />;
}

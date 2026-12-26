import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { TicketSheet } from "@/components/TicketSheet";
import { loadPage } from "@/lib/bff";
import { TICKET_KEY_PATTERN, type TicketDetail } from "@/lib/inbox";

export const metadata: Metadata = { title: "Chat · BizPilot" };

export const dynamic = "force-dynamic";

export default async function TicketPage({ params }: { params: Promise<{ ticketKey: string }> }) {
  const { ticketKey } = await params;
  if (!TICKET_KEY_PATTERN.test(ticketKey)) notFound();
  const result = await loadPage<TicketDetail>(`/api/v1/inbox/${ticketKey}`);
  if (result.state === "not_found") notFound();
  const ready = result.state === "ready";
  return <TicketSheet
    workspaceName={result.workspaceName}
    roleLabel={ready ? result.workspace.role : "Session unavailable"}
    state={result.state}
    detail={ready ? result.view : null}
    permissions={ready ? result.workspace.permissions : []}
  />;
}

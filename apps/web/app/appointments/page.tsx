import type { Metadata } from "next";
import { AppointmentsBoard } from "@/components/AppointmentsBoard";
import { loadAppointmentsWorkspace } from "@/lib/bff";

export const metadata: Metadata = { title: "Appointments · BizPilot" };

export const dynamic = "force-dynamic";

export default async function AppointmentsPage() {
  const result = await loadAppointmentsWorkspace();
  const ready = result.state === "ready";
  return <AppointmentsBoard
    workspaceName={result.workspaceName}
    roleLabel={ready ? result.workspace.role : "Session unavailable"}
    state={result.state}
    view={ready ? result.view : null}
  />;
}

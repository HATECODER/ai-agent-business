import type { Metadata } from "next";
import { Dashboard } from "@/components/Dashboard";
import { approvableActions } from "@/lib/agent-types";
import { loadDashboard } from "@/lib/bff";
import { greeting } from "@/lib/dashboard";

export const metadata: Metadata = { title: "Dashboard · BizPilot" };

export const dynamic = "force-dynamic";

function dhakaNow(): { hour: number; label: string } {
  const now = new Date();
  const hour = Number(new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Dhaka", hour: "numeric", hourCycle: "h23" }).format(now));
  const label = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Dhaka", weekday: "long", day: "numeric", month: "long" }).format(now);
  return { hour, label };
}

export default async function DashboardPage() {
  const result = await loadDashboard();
  const ready = result.state === "ready";
  const { hour, label } = dhakaNow();
  return <Dashboard
    workspaceName={result.workspaceName}
    roleLabel={ready ? result.workspace.role : "Session unavailable"}
    state={result.state}
    data={ready ? result.data : null}
    approvable={ready ? approvableActions(result.workspace.permissions) : []}
    canLogLeads={ready && result.workspace.permissions.includes("leads.log")}
    greeting={greeting(hour)}
    dateLabel={label}
  />;
}

import type { Metadata } from "next";
import { BusinessProfileForm } from "@/components/BusinessProfileForm";
import { loadProfileWorkspace } from "@/lib/bff";

export const metadata: Metadata = { title: "Business profile · BizPilot" };

export const dynamic = "force-dynamic";

export default async function ProfilePage() {
  const result = await loadProfileWorkspace();
  const ready = result.state === "ready";
  return <BusinessProfileForm
    workspaceName={result.workspaceName}
    roleLabel={ready ? result.workspace.role : "Session unavailable"}
    state={result.state}
    profile={ready ? result.view.profile : null}
    canEdit={ready && result.view.can_edit}
    payment={ready ? result.payment : undefined}
    canEditPayment={ready && result.workspace.permissions.includes("finance.payment.record")}
  />;
}

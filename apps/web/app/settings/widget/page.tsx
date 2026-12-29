import type { Metadata } from "next";

import { WidgetSettingsForm } from "@/components/WidgetSettingsForm";
import { loadPage } from "@/lib/bff";
import { hasCompleteBffConfiguration, readBffConfig } from "@/lib/bff-config";
import type { WidgetSettings } from "@/lib/widget";

export const metadata: Metadata = { title: "Customer chat · BizPilot" };

export const dynamic = "force-dynamic";

export default async function WidgetSettingsPage() {
  const result = await loadPage<WidgetSettings>("/api/v1/widget-settings");
  const ready = result.state === "ready";
  return <WidgetSettingsForm
    workspaceName={result.workspaceName}
    roleLabel={ready ? result.workspace.role : "Session unavailable"}
    state={result.state}
    settings={ready ? result.view : null}
    appUrl={hasCompleteBffConfiguration() ? readBffConfig().appBaseUrl : ""}
  />;
}

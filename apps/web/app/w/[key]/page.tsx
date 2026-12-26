import type { Metadata } from "next";

import { WidgetChat } from "@/components/WidgetChat";
import { publicApiGet } from "@/lib/bff";
import { hasCompleteBffConfiguration } from "@/lib/bff-config";
import { WIDGET_KEY_PATTERN, type WidgetConfig } from "@/lib/widget";

export const metadata: Metadata = { title: "Chat with the shop", robots: { index: false, follow: false }, referrer: "no-referrer" };

export const dynamic = "force-dynamic";

async function loadConfig(key: string): Promise<WidgetConfig | null> {
  if (!WIDGET_KEY_PATTERN.test(key) || !hasCompleteBffConfiguration()) return null;
  try {
    const response = await publicApiGet(`/api/v1/public/widget/${key}`);
    return response.ok ? (await response.json()) as WidgetConfig : null;
  } catch { return null; }
}

/** The chat shown inside widget.js's frame. proxy.ts limits which websites may frame it. */
export default async function WidgetPage({ params, searchParams }: { params: Promise<{ key: string }>; searchParams: Promise<{ o?: string | string[] }> }) {
  const { key } = await params;
  const { o } = await searchParams;
  const config = await loadConfig(key);
  const siteKey = process.env.BIZPILOT_TURNSTILE_SITE_KEY?.trim() ?? "";
  if (!config || !siteKey) {
    return <main className="widget-page"><p className="widget-closed">This chat is not available right now. · এই মুহূর্তে চ্যাট বন্ধ আছে।</p></main>;
  }
  return <WidgetChat widgetKey={key} config={config} siteKey={siteKey} passedOrigin={typeof o === "string" ? o : null} />;
}

import { NextRequest } from "next/server";

import { forwardJson } from "@/lib/bff";
import { guardedJson } from "@/lib/bff-guard";
import { parseWidgetSettings } from "@/lib/widget";

export const runtime = "nodejs";

export async function PUT(request: NextRequest): Promise<Response> {
  const checked = await guardedJson(request, true);
  if (checked instanceof Response) return checked;
  const settings = parseWidgetSettings(checked.body);
  if (!settings) return Response.json({ detail: "Check the settings and try again." }, { status: 422 });
  return forwardJson("/api/v1/widget-settings", settings, "Chat settings unavailable.", "PUT");
}

import { NextRequest } from "next/server";

import { forwardJson } from "@/lib/bff";
import { guardedJson } from "@/lib/bff-guard";
import { parseLead } from "@/lib/leads";

export const runtime = "nodejs";

export async function POST(request: NextRequest): Promise<Response> {
  const checked = await guardedJson(request, true);
  if (checked instanceof Response) return checked;
  const lead = parseLead(checked.body);
  if (!lead) return Response.json({ detail: "Enter a name and choose where the lead came from." }, { status: 422 });
  return forwardJson("/api/v1/leads", lead, "Leads unavailable.");
}

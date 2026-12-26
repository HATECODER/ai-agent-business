import { NextRequest } from "next/server";

import { forwardJson } from "@/lib/bff";
import { guardedJson } from "@/lib/bff-guard";
import { LEAD_KEY_PATTERN, parseContact, parseLeadChange } from "@/lib/leads";

export const runtime = "nodejs";

/** contact: record a call, message or note. propose-update: ask for a change that a manager approves. */
export async function POST(request: NextRequest, { params }: { params: Promise<{ leadKey: string; action: string }> }): Promise<Response> {
  const checked = await guardedJson(request, true);
  if (checked instanceof Response) return checked;
  const { leadKey, action } = await params;
  if (!LEAD_KEY_PATTERN.test(leadKey) || (action !== "contact" && action !== "propose-update")) return Response.json({ detail: "Lead not found." }, { status: 404 });
  const body = action === "contact" ? parseContact(checked.body) : parseLeadChange(checked.body);
  if (!body) return Response.json({ detail: action === "contact" ? "Write a short note first." : "Choose something to change." }, { status: 422 });
  return forwardJson(`/api/v1/leads/${leadKey}/${action}`, body, "Leads unavailable.");
}

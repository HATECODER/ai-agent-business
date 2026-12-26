import { NextRequest } from "next/server";

import { forwardJson } from "@/lib/bff";
import { guardedJson } from "@/lib/bff-guard";
import { followUpCall } from "@/lib/follow-ups";

export const runtime = "nodejs";

/** draft: file a starting message for approval. dismiss: put this person off for three days. */
export async function POST(request: NextRequest, { params }: { params: Promise<{ subjectKey: string; action: string }> }): Promise<Response> {
  const checked = await guardedJson(request, false);
  if (checked instanceof Response) return checked;
  const { subjectKey, action } = await params;
  const call = followUpCall(subjectKey, action);
  if (!call) return Response.json({ detail: "Follow-up not found." }, { status: 404 });
  return forwardJson(call.path, call.body, "Follow-ups unavailable.");
}

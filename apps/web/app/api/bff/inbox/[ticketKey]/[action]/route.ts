import { NextRequest } from "next/server";

import { forwardJson } from "@/lib/bff";
import { guardedJson } from "@/lib/bff-guard";
import { ticketCall } from "@/lib/inbox";

export const runtime = "nodejs";

/** reply: show a message in the visitor's chat. assign: take the chat. resolve: let the AI answer again. */
export async function POST(request: NextRequest, { params }: { params: Promise<{ ticketKey: string; action: string }> }): Promise<Response> {
  const { ticketKey, action } = await params;
  const checked = await guardedJson(request, action === "reply");
  if (checked instanceof Response) return checked;
  const call = ticketCall(ticketKey, action, checked.body);
  if (!call) return Response.json({ detail: action === "reply" ? "Write a message of up to 1,000 characters." : "Chat not found." }, { status: action === "reply" ? 422 : 404 });
  return forwardJson(call.path, call.body, "Inbox unavailable.");
}

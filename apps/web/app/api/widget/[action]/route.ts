import { NextRequest } from "next/server";

import { publicApiPost } from "@/lib/bff";
import { guardedJson } from "@/lib/bff-guard";
import { relayJson } from "@/lib/bff-relay";
import { visitorAddress, widgetCall } from "@/lib/widget";

export const runtime = "nodejs";

/** The website chat's calls. No login: a session starts with a visitor check, then its token is the key. */
export async function POST(request: NextRequest, { params }: { params: Promise<{ action: string }> }): Promise<Response> {
  const checked = await guardedJson(request, true);
  if (checked instanceof Response) return checked;
  const call = widgetCall((await params).action, checked.body);
  if (!call) return Response.json({ detail: "Check your message and try again." }, { status: 422 });
  try {
    return await relayJson(await publicApiPost(call.path, { ...call.body, visitor: visitorAddress(request.headers.get("x-forwarded-for")) }));
  } catch {
    return Response.json({ detail: "The chat is unavailable right now." }, { status: 503 });
  }
}

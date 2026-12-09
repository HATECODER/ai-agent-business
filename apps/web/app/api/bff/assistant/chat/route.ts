import { NextRequest } from "next/server";

import { parseChatBody } from "@/lib/agent-types";
import { forwardAssistantChat } from "@/lib/bff";
import { hasCompleteBffConfiguration, isTrustedMutationOrigin, readBffConfig } from "@/lib/bff-config";

export const runtime = "nodejs";

export async function POST(request: NextRequest): Promise<Response> {
  if (!hasCompleteBffConfiguration()) return Response.json({ detail: "Merchant session is not configured." }, { status: 503 });
  const config = readBffConfig();
  if (!isTrustedMutationOrigin(request.headers.get("origin"), config.appBaseUrl)) return Response.json({ detail: "Request origin denied." }, { status: 403 });
  let payload: unknown;
  try { payload = await request.json(); } catch { return Response.json({ detail: "Enter a message." }, { status: 400 }); }
  const body = parseChatBody(payload);
  if (!body) return Response.json({ detail: "Message must be between 2 and 1000 characters." }, { status: 422 });
  return forwardAssistantChat(body);
}

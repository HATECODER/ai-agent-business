import { NextRequest } from "next/server";

import { AGENT_ID_PATTERN, parseChatBody } from "@/lib/agent-types";
import { forwardAgentChat } from "@/lib/bff";
import { hasCompleteBffConfiguration, isTrustedMutationOrigin, readBffConfig } from "@/lib/bff-config";

export const runtime = "nodejs";

export async function POST(request: NextRequest, { params }: { params: Promise<{ agentId: string }> }): Promise<Response> {
  if (!hasCompleteBffConfiguration()) return Response.json({ detail: "Merchant session is not configured." }, { status: 503 });
  const config = readBffConfig();
  if (!isTrustedMutationOrigin(request.headers.get("origin"), config.appBaseUrl)) return Response.json({ detail: "Request origin denied." }, { status: 403 });
  const { agentId } = await params;
  if (!AGENT_ID_PATTERN.test(agentId)) return Response.json({ detail: "Agent not found." }, { status: 404 });
  let payload: unknown;
  try { payload = await request.json(); } catch { return Response.json({ detail: "Enter a message." }, { status: 400 }); }
  const body = parseChatBody(payload);
  if (!body) return Response.json({ detail: "Message must be between 2 and 1000 characters." }, { status: 422 });
  return forwardAgentChat(agentId, body.message, body.history);
}

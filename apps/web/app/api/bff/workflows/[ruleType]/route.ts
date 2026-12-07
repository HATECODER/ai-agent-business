import { NextRequest } from "next/server";

import { isWorkflowRuleType, parseWorkflowRuleBody } from "@/lib/agent-types";
import { forwardWorkflowSave } from "@/lib/bff";
import { hasCompleteBffConfiguration, isTrustedMutationOrigin, readBffConfig } from "@/lib/bff-config";

export const runtime = "nodejs";

export async function PUT(request: NextRequest, { params }: { params: Promise<{ ruleType: string }> }): Promise<Response> {
  if (!hasCompleteBffConfiguration()) return Response.json({ detail: "Merchant session is not configured." }, { status: 503 });
  const config = readBffConfig();
  if (!isTrustedMutationOrigin(request.headers.get("origin"), config.appBaseUrl)) return Response.json({ detail: "Request origin denied." }, { status: 403 });
  const { ruleType } = await params;
  if (!isWorkflowRuleType(ruleType)) return Response.json({ detail: "Workflow rule not found." }, { status: 404 });
  const raw = await request.text();
  if (raw.length > 500) return Response.json({ detail: "Request is too long." }, { status: 413 });
  let payload: unknown;
  try { payload = JSON.parse(raw); } catch { return Response.json({ detail: "Invalid request." }, { status: 400 }); }
  const body = parseWorkflowRuleBody(payload);
  if (!body) return Response.json({ detail: "Invalid rule settings." }, { status: 422 });
  return forwardWorkflowSave(ruleType, body);
}

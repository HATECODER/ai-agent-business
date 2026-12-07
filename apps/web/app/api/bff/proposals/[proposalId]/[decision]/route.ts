import { NextRequest } from "next/server";

import { UUID_PATTERN } from "@/lib/agent-types";
import { forwardProposalDecision } from "@/lib/bff";
import { hasCompleteBffConfiguration, isTrustedMutationOrigin, readBffConfig } from "@/lib/bff-config";

export const runtime = "nodejs";

export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ proposalId: string; decision: string }> },
): Promise<Response> {
  if (!hasCompleteBffConfiguration()) return Response.json({ detail: "Merchant session is not configured." }, { status: 503 });
  const config = readBffConfig();
  if (!isTrustedMutationOrigin(request.headers.get("origin"), config.appBaseUrl)) return Response.json({ detail: "Request origin denied." }, { status: 403 });
  const { proposalId, decision } = await params;
  if (!UUID_PATTERN.test(proposalId) || (decision !== "approve" && decision !== "reject")) {
    return Response.json({ detail: "Proposal not found." }, { status: 404 });
  }
  return forwardProposalDecision(proposalId, decision);
}

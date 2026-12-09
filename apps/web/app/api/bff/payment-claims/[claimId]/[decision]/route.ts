import { NextRequest } from "next/server";

import { UUID_PATTERN } from "@/lib/agent-types";
import { forwardClaimDecision } from "@/lib/bff";
import { hasCompleteBffConfiguration, isTrustedMutationOrigin, readBffConfig } from "@/lib/bff-config";

export const runtime = "nodejs";

/** propose: turn a customer's report into a Record payment card. dismiss: close it. */
export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ claimId: string; decision: string }> },
): Promise<Response> {
  if (!hasCompleteBffConfiguration()) return Response.json({ detail: "Merchant session is not configured." }, { status: 503 });
  const config = readBffConfig();
  if (!isTrustedMutationOrigin(request.headers.get("origin"), config.appBaseUrl)) return Response.json({ detail: "Request origin denied." }, { status: 403 });
  const { claimId, decision } = await params;
  if (!UUID_PATTERN.test(claimId) || (decision !== "propose" && decision !== "dismiss")) {
    return Response.json({ detail: "Payment report not found." }, { status: 404 });
  }
  return forwardClaimDecision(claimId, decision);
}

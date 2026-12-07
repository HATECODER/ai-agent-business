import { NextRequest } from "next/server";

import { UUID_PATTERN } from "@/lib/agent-types";
import { forwardPurchaseArchive } from "@/lib/bff";
import { hasCompleteBffConfiguration, isTrustedMutationOrigin, readBffConfig } from "@/lib/bff-config";

export const runtime = "nodejs";

export async function POST(request: NextRequest, { params }: { params: Promise<{ draftId: string }> }): Promise<Response> {
  if (!hasCompleteBffConfiguration()) return Response.json({ detail: "Merchant session is not configured." }, { status: 503 });
  const config = readBffConfig();
  if (!isTrustedMutationOrigin(request.headers.get("origin"), config.appBaseUrl)) return Response.json({ detail: "Request origin denied." }, { status: 403 });
  const { draftId } = await params;
  if (!UUID_PATTERN.test(draftId)) return Response.json({ detail: "Purchase draft not found." }, { status: 404 });
  return forwardPurchaseArchive(draftId);
}

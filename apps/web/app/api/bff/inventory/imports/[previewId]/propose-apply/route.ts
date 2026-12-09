import { NextRequest } from "next/server";

import { UUID_PATTERN } from "@/lib/agent-types";
import { forwardImportApplyProposal } from "@/lib/bff";
import { hasCompleteBffConfiguration, isTrustedMutationOrigin, readBffConfig } from "@/lib/bff-config";

export const runtime = "nodejs";

/** Ask for approval to apply a ready CSV preview. Nothing changes until it is approved. */
export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ previewId: string }> },
): Promise<Response> {
  if (!hasCompleteBffConfiguration()) return Response.json({ detail: "Merchant session is not configured." }, { status: 503 });
  const config = readBffConfig();
  if (!isTrustedMutationOrigin(request.headers.get("origin"), config.appBaseUrl)) return Response.json({ detail: "Request origin denied." }, { status: 403 });
  const { previewId } = await params;
  if (!UUID_PATTERN.test(previewId)) return Response.json({ detail: "Import preview not found." }, { status: 404 });
  return forwardImportApplyProposal(previewId);
}

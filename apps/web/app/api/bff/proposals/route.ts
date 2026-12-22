import { forwardPendingApprovals } from "@/lib/bff";
import { hasCompleteBffConfiguration } from "@/lib/bff-config";

export const runtime = "nodejs";

/** Read-only: the session's pending proposals. Decisions go through ./[proposalId]/[decision]. */
export async function GET(): Promise<Response> {
  if (!hasCompleteBffConfiguration()) return Response.json({ detail: "Merchant session is not configured." }, { status: 503 });
  return forwardPendingApprovals();
}

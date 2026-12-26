import { forwardInboxCount } from "@/lib/bff";
import { hasCompleteBffConfiguration } from "@/lib/bff-config";

export const runtime = "nodejs";

/** Read-only: how many website chats wait for a person, for the sidebar badge. */
export async function GET(): Promise<Response> {
  if (!hasCompleteBffConfiguration()) return Response.json({ detail: "Merchant session is not configured." }, { status: 503 });
  return forwardInboxCount();
}

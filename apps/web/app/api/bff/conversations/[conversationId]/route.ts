import { UUID_PATTERN } from "@/lib/agent-types";
import { forwardConversation } from "@/lib/bff";
import { hasCompleteBffConfiguration } from "@/lib/bff-config";

export const runtime = "nodejs";

export async function GET(_request: Request, { params }: { params: Promise<{ conversationId: string }> }): Promise<Response> {
  if (!hasCompleteBffConfiguration()) return Response.json({ detail: "Merchant session is not configured." }, { status: 503 });
  const { conversationId } = await params;
  if (!UUID_PATTERN.test(conversationId)) return Response.json({ detail: "Conversation not found." }, { status: 404 });
  return forwardConversation(conversationId);
}

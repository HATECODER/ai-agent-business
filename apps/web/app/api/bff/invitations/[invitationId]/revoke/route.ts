import { NextRequest } from "next/server";

import { UUID_PATTERN } from "@/lib/agent-types";
import { forwardInviteRevoke } from "@/lib/bff";
import { guardedJson } from "@/lib/bff-guard";

export const runtime = "nodejs";

export async function POST(request: NextRequest, { params }: { params: Promise<{ invitationId: string }> }): Promise<Response> {
  const checked = await guardedJson(request, false);
  if (checked instanceof Response) return checked;
  const { invitationId } = await params;
  if (!UUID_PATTERN.test(invitationId)) return Response.json({ detail: "Invitation not found." }, { status: 404 });
  return forwardInviteRevoke(invitationId);
}

import { NextRequest } from "next/server";

import { UUID_PATTERN } from "@/lib/agent-types";
import { forwardMemberRevoke } from "@/lib/bff";
import { guardedJson } from "@/lib/bff-guard";

export const runtime = "nodejs";

export async function POST(request: NextRequest, { params }: { params: Promise<{ membershipId: string }> }): Promise<Response> {
  const checked = await guardedJson(request, false);
  if (checked instanceof Response) return checked;
  const { membershipId } = await params;
  if (!UUID_PATTERN.test(membershipId)) return Response.json({ detail: "Member not found." }, { status: 404 });
  return forwardMemberRevoke(membershipId);
}

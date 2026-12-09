import { NextRequest } from "next/server";

import { UUID_PATTERN } from "@/lib/agent-types";
import { forwardMemberRole } from "@/lib/bff";
import { guardedJson } from "@/lib/bff-guard";
import { isRole } from "@/lib/workspaces";

export const runtime = "nodejs";

export async function PUT(request: NextRequest, { params }: { params: Promise<{ membershipId: string }> }): Promise<Response> {
  const checked = await guardedJson(request, true);
  if (checked instanceof Response) return checked;
  const { membershipId } = await params;
  if (!UUID_PATTERN.test(membershipId)) return Response.json({ detail: "Member not found." }, { status: 404 });
  if (!isRole(checked.body.role)) return Response.json({ detail: "Choose a role." }, { status: 422 });
  return forwardMemberRole(membershipId, checked.body.role);
}

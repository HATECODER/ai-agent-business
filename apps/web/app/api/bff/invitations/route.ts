import { NextRequest } from "next/server";

import { forwardInvite } from "@/lib/bff";
import { guardedJson } from "@/lib/bff-guard";
import { parseInvite } from "@/lib/workspaces";

export const runtime = "nodejs";

export async function POST(request: NextRequest): Promise<Response> {
  const checked = await guardedJson(request, true);
  if (checked instanceof Response) return checked;
  const invite = parseInvite(checked.body);
  if (!invite) return Response.json({ detail: "Enter a valid email address and choose a role." }, { status: 422 });
  return forwardInvite(invite);
}

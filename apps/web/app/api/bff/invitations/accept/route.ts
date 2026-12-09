import { NextRequest } from "next/server";

import { acceptInvitation } from "@/lib/bff";
import { guardedJson } from "@/lib/bff-guard";
import { INVITE_TOKEN_PATTERN } from "@/lib/workspaces";

export const runtime = "nodejs";

export async function POST(request: NextRequest): Promise<Response> {
  const checked = await guardedJson(request, true);
  if (checked instanceof Response) return checked;
  const token = checked.body.token;
  if (typeof token !== "string" || !INVITE_TOKEN_PATTERN.test(token)) return Response.json({ detail: "This invitation link is not valid." }, { status: 404 });
  return acceptInvitation(token);
}

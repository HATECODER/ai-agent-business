import { NextRequest } from "next/server";

import { forwardPortalInvite } from "@/lib/bff";
import { guardedJson } from "@/lib/bff-guard";
import { parsePortalInvite } from "@/lib/customer-area";

export const runtime = "nodejs";

/** Create a customer-portal invitation link for one customer or lead. */
export async function POST(request: NextRequest): Promise<Response> {
  const checked = await guardedJson(request, true);
  if (checked instanceof Response) return checked;
  const invite = parsePortalInvite(checked.body);
  if (!invite) return Response.json({ detail: "Enter a valid email address, or leave it empty." }, { status: 422 });
  return forwardPortalInvite(invite);
}

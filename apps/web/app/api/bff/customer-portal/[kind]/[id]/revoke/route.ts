import { NextRequest } from "next/server";

import { UUID_PATTERN } from "@/lib/agent-types";
import { forwardPortalRevoke } from "@/lib/bff";
import { guardedJson } from "@/lib/bff-guard";

export const runtime = "nodejs";

/** Cancel a waiting portal invitation, or take a customer's portal access away. */
export async function POST(request: NextRequest, { params }: { params: Promise<{ kind: string; id: string }> }): Promise<Response> {
  const checked = await guardedJson(request, false);
  if (checked instanceof Response) return checked;
  const { kind, id } = await params;
  if ((kind !== "invitations" && kind !== "links") || !UUID_PATTERN.test(id)) return Response.json({ detail: "Not found." }, { status: 404 });
  return forwardPortalRevoke(kind, id);
}

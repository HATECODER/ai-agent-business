import { NextRequest } from "next/server";

import { linkCustomer } from "@/lib/bff";
import { guardedJson } from "@/lib/bff-guard";
import { parseLinkBody } from "@/lib/customer-area";

export const runtime = "nodejs";

/** Save a quotation, pay or invitation link to the signed-in customer's account. */
export async function POST(request: NextRequest): Promise<Response> {
  const checked = await guardedJson(request, true);
  if (checked instanceof Response) return checked;
  const link = parseLinkBody(checked.body);
  if (!link) return Response.json({ detail: "This link is not valid." }, { status: 404 });
  return linkCustomer(link.kind, link.token);
}

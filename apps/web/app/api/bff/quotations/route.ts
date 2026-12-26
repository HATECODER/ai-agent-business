import { NextRequest } from "next/server";

import { forwardJson } from "@/lib/bff";
import { guardedJson } from "@/lib/bff-guard";
import { parseQuote } from "@/lib/quotations";

export const runtime = "nodejs";

/** Ask for a quotation. The API fills in prices; an owner or admin approves it. */
export async function POST(request: NextRequest): Promise<Response> {
  const checked = await guardedJson(request, true);
  if (checked instanceof Response) return checked;
  const body = parseQuote(checked.body);
  if (!body) return Response.json({ detail: "Choose who it is for, and at least one product with a quantity." }, { status: 422 });
  return forwardJson("/api/v1/quotations/propose", body, "Quotations unavailable.");
}

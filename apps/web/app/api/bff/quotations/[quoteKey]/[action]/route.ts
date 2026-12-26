import { NextRequest } from "next/server";

import { forwardJson } from "@/lib/bff";
import { guardedJson } from "@/lib/bff-guard";
import { QUOTE_ACTIONS, QUOTE_KEY_PATTERN } from "@/lib/quotations";

export const runtime = "nodejs";

/** share: a fresh customer link. cancel: stop it. convert: ask to turn it into an order. */
export async function POST(request: NextRequest, { params }: { params: Promise<{ quoteKey: string; action: string }> }): Promise<Response> {
  const checked = await guardedJson(request, false);
  if (checked instanceof Response) return checked;
  const { quoteKey, action } = await params;
  if (!QUOTE_KEY_PATTERN.test(quoteKey) || !(QUOTE_ACTIONS as readonly string[]).includes(action)) return Response.json({ detail: "Quotation not found." }, { status: 404 });
  return forwardJson(`/api/v1/quotations/${quoteKey}/${action}`, undefined, "Quotations unavailable.");
}

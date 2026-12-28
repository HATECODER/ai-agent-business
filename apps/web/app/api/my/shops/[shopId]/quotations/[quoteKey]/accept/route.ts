import { NextRequest } from "next/server";

import { forwardMyDocument } from "@/lib/bff";
import { guardedJson } from "@/lib/bff-guard";
import { DOC_KEY_PATTERN, isShopId } from "@/lib/customer-area";

export const runtime = "nodejs";

/** Accept a quotation from the customer area, as the signed-in customer. */
export async function POST(request: NextRequest, { params }: { params: Promise<{ shopId: string; quoteKey: string }> }): Promise<Response> {
  const checked = await guardedJson(request, false);
  if (checked instanceof Response) return checked;
  const { shopId, quoteKey } = await params;
  if (!isShopId(shopId) || !DOC_KEY_PATTERN.test(quoteKey)) return Response.json({ detail: "Not found." }, { status: 404 });
  return forwardMyDocument(`/api/v1/my/shops/${shopId}/quotations/${encodeURIComponent(quoteKey)}/accept`);
}

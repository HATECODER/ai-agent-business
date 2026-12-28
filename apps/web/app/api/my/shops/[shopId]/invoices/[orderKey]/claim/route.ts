import { NextRequest } from "next/server";

import { forwardMyDocument } from "@/lib/bff";
import { guardedJson } from "@/lib/bff-guard";
import { DOC_KEY_PATTERN, isShopId } from "@/lib/customer-area";
import { parseClaimBody } from "@/lib/pay";

export const runtime = "nodejs";

/** Report a payment from the customer area, as the signed-in customer. The shop still confirms it. */
export async function POST(request: NextRequest, { params }: { params: Promise<{ shopId: string; orderKey: string }> }): Promise<Response> {
  const checked = await guardedJson(request, true);
  if (checked instanceof Response) return checked;
  const { shopId, orderKey } = await params;
  if (!isShopId(shopId) || !DOC_KEY_PATTERN.test(orderKey)) return Response.json({ detail: "Not found." }, { status: 404 });
  const body = parseClaimBody(checked.body);
  if (!body) return Response.json({ detail: "Check the transaction ID (8 to 12 letters and numbers) and the last 3 digits of your number." }, { status: 422 });
  return forwardMyDocument(`/api/v1/my/shops/${shopId}/invoices/${encodeURIComponent(orderKey)}/claim`, body);
}

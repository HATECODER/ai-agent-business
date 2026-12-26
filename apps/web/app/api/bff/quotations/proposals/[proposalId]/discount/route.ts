import { NextRequest } from "next/server";

import { UUID_PATTERN } from "@/lib/agent-types";
import { forwardJson } from "@/lib/bff";
import { guardedJson } from "@/lib/bff-guard";
import { parseDiscount } from "@/lib/quotations";

export const runtime = "nodejs";

/** The owner's discount on a waiting quotation: the API replaces the proposal, which is then approved as shown. */
export async function POST(request: NextRequest, { params }: { params: Promise<{ proposalId: string }> }): Promise<Response> {
  const checked = await guardedJson(request, true);
  if (checked instanceof Response) return checked;
  const { proposalId } = await params;
  if (!UUID_PATTERN.test(proposalId)) return Response.json({ detail: "Quotation not found." }, { status: 404 });
  const body = parseDiscount(checked.body);
  if (!body) return Response.json({ detail: "Enter the discount in whole taka." }, { status: 422 });
  return forwardJson(`/api/v1/quotations/proposals/${proposalId}/discount`, body, "Quotations unavailable.");
}

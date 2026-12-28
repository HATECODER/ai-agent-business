import { NextRequest } from "next/server";

import { forwardPortalAccess } from "@/lib/bff";
import { hasCompleteBffConfiguration } from "@/lib/bff-config";
import { parsePortalTarget, portalQuery } from "@/lib/customer-area";

export const runtime = "nodejs";

/** Who can open this customer or lead in the customer portal (staff only; the API checks the role). */
export async function GET(request: NextRequest): Promise<Response> {
  if (!hasCompleteBffConfiguration()) return Response.json({ detail: "Merchant session is not configured." }, { status: 503 });
  const params = request.nextUrl.searchParams;
  const target = parsePortalTarget({ customer_key: params.get("customer_key") ?? undefined, lead_key: params.get("lead_key") ?? undefined });
  if (!target) return Response.json({ detail: "Customer or lead not found." }, { status: 404 });
  return forwardPortalAccess(portalQuery(target));
}

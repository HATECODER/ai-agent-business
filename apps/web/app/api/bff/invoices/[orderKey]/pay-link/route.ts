import { NextRequest } from "next/server";

import { ORDER_KEY_PATTERN } from "@/lib/agent-types";
import { forwardPayLink } from "@/lib/bff";
import { hasCompleteBffConfiguration, isTrustedMutationOrigin, readBffConfig } from "@/lib/bff-config";

export const runtime = "nodejs";

export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ orderKey: string }> },
): Promise<Response> {
  if (!hasCompleteBffConfiguration()) return Response.json({ detail: "Merchant session is not configured." }, { status: 503 });
  const config = readBffConfig();
  if (!isTrustedMutationOrigin(request.headers.get("origin"), config.appBaseUrl)) return Response.json({ detail: "Request origin denied." }, { status: 403 });
  const { orderKey } = await params;
  if (!ORDER_KEY_PATTERN.test(orderKey)) return Response.json({ detail: "Invoice not found." }, { status: 404 });
  return forwardPayLink(orderKey);
}

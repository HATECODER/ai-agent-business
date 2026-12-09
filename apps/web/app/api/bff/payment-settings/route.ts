import { NextRequest } from "next/server";

import { forwardPaymentSettings } from "@/lib/bff";
import { hasCompleteBffConfiguration, isTrustedMutationOrigin, readBffConfig } from "@/lib/bff-config";
import { parsePaymentSettings } from "@/lib/pay";

export const runtime = "nodejs";

export async function PUT(request: NextRequest): Promise<Response> {
  if (!hasCompleteBffConfiguration()) return Response.json({ detail: "Merchant session is not configured." }, { status: 503 });
  const config = readBffConfig();
  if (!isTrustedMutationOrigin(request.headers.get("origin"), config.appBaseUrl)) return Response.json({ detail: "Request origin denied." }, { status: 403 });
  let payload: unknown;
  try { payload = await request.json(); } catch { return Response.json({ detail: "Enter the payment details." }, { status: 400 }); }
  const body = parsePaymentSettings(payload);
  if (typeof body === "string") return Response.json({ detail: body }, { status: 422 });
  return forwardPaymentSettings(body);
}

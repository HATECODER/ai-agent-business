import { NextRequest } from "next/server";

import { forwardPublicClaim } from "@/lib/bff";
import { hasCompleteBffConfiguration, isTrustedMutationOrigin, readBffConfig } from "@/lib/bff-config";
import { PAY_TOKEN_PATTERN, parseClaimBody } from "@/lib/pay";

export const runtime = "nodejs";

/** A customer's payment report from the public pay page. No login: the link token is the key. */
export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ token: string }> },
): Promise<Response> {
  if (!hasCompleteBffConfiguration()) return Response.json({ detail: "This page is unavailable right now." }, { status: 503 });
  const config = readBffConfig();
  if (!isTrustedMutationOrigin(request.headers.get("origin"), config.appBaseUrl)) return Response.json({ detail: "Request origin denied." }, { status: 403 });
  const { token } = await params;
  if (!PAY_TOKEN_PATTERN.test(token)) return Response.json({ detail: "This payment link is not valid." }, { status: 404 });
  let payload: unknown;
  try { payload = await request.json(); } catch { return Response.json({ detail: "Fill in the form." }, { status: 400 }); }
  const body = parseClaimBody(payload);
  if (!body) return Response.json({ detail: "Check the transaction ID (8 to 12 letters and numbers) and the last 3 digits of your number." }, { status: 422 });
  return forwardPublicClaim(token, body);
}

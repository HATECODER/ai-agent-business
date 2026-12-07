import { NextRequest } from "next/server";

import { parseProfileBody } from "@/lib/agent-types";
import { forwardProfileSave } from "@/lib/bff";
import { hasCompleteBffConfiguration, isTrustedMutationOrigin, readBffConfig } from "@/lib/bff-config";

export const runtime = "nodejs";

const MAX_BODY_CHARS = 4000;

export async function PUT(request: NextRequest): Promise<Response> {
  if (!hasCompleteBffConfiguration()) return Response.json({ detail: "Merchant session is not configured." }, { status: 503 });
  const config = readBffConfig();
  if (!isTrustedMutationOrigin(request.headers.get("origin"), config.appBaseUrl)) return Response.json({ detail: "Request origin denied." }, { status: 403 });
  const raw = await request.text();
  if (raw.length > MAX_BODY_CHARS) return Response.json({ detail: "Profile is too long." }, { status: 413 });
  let payload: unknown;
  try { payload = JSON.parse(raw); } catch { return Response.json({ detail: "Invalid profile." }, { status: 400 }); }
  const body = parseProfileBody(payload);
  if (!body) return Response.json({ detail: "Check the fields: shop name needs 2–80 characters and texts must fit their limits." }, { status: 422 });
  return forwardProfileSave(body);
}

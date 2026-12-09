import "server-only";

import { NextRequest } from "next/server";

import { hasCompleteBffConfiguration, isTrustedMutationOrigin, readBffConfig } from "./bff-config";

/** Shared checks for browser mutations: configured, same-origin, and a JSON object body. */
export async function guardedJson(request: NextRequest, needsBody: boolean): Promise<{ body: Record<string, unknown> } | Response> {
  if (!hasCompleteBffConfiguration()) return Response.json({ detail: "Merchant session is not configured." }, { status: 503 });
  if (!isTrustedMutationOrigin(request.headers.get("origin"), readBffConfig().appBaseUrl)) {
    return Response.json({ detail: "Request origin denied." }, { status: 403 });
  }
  if (!needsBody) return { body: {} };
  if (Number(request.headers.get("content-length") ?? "0") > 4096) return Response.json({ detail: "Request too large." }, { status: 413 });
  try {
    const body: unknown = await request.json();
    if (body && typeof body === "object" && !Array.isArray(body)) return { body: body as Record<string, unknown> };
  } catch { /* fall through */ }
  return Response.json({ detail: "Invalid request." }, { status: 400 });
}

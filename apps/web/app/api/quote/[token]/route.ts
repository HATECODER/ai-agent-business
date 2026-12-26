import { NextRequest } from "next/server";

import { publicApiPost } from "@/lib/bff";
import { guardedJson } from "@/lib/bff-guard";
import { PAY_TOKEN_PATTERN } from "@/lib/pay";

export const runtime = "nodejs";

/** A customer accepts a quotation on its public page. No login: the link token is the key. */
export async function POST(request: NextRequest, { params }: { params: Promise<{ token: string }> }): Promise<Response> {
  const checked = await guardedJson(request, false);
  if (checked instanceof Response) return checked;
  const { token } = await params;
  if (!PAY_TOKEN_PATTERN.test(token)) return Response.json({ detail: "This link is not valid." }, { status: 404 });
  try {
    const upstream = await publicApiPost("/api/v1/public/quotation/accept", { token });
    return new Response(await upstream.arrayBuffer(), { status: upstream.status, headers: { "Content-Type": "application/json", "Cache-Control": "no-store" } });
  } catch {
    return Response.json({ detail: "This page is unavailable right now." }, { status: 503 });
  }
}

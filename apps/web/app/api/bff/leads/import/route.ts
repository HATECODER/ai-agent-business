import { NextRequest } from "next/server";

import { forwardFile } from "@/lib/bff";
import { guardedJson } from "@/lib/bff-guard";

export const runtime = "nodejs";

const MAX_BYTES = 512 * 1024;

export async function POST(request: NextRequest): Promise<Response> {
  const checked = await guardedJson(request, false);
  if (checked instanceof Response) return checked;
  if (Number(request.headers.get("content-length") ?? "0") > MAX_BYTES + 16 * 1024) return Response.json({ detail: "The file must be under 512 KB." }, { status: 413 });
  let file: unknown = null;
  try { file = (await request.formData()).get("file"); } catch { /* handled below */ }
  if (!(file instanceof File) || file.size === 0 || file.size > MAX_BYTES) return Response.json({ detail: "Choose one CSV file under 512 KB." }, { status: 422 });
  return forwardFile("/api/v1/leads/import", file, "Lead import unavailable.");
}

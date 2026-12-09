import { NextRequest } from "next/server";

import { createWorkspace } from "@/lib/bff";
import { guardedJson } from "@/lib/bff-guard";
import { parseWorkspaceName } from "@/lib/workspaces";

export const runtime = "nodejs";

export async function POST(request: NextRequest): Promise<Response> {
  const checked = await guardedJson(request, true);
  if (checked instanceof Response) return checked;
  const name = parseWorkspaceName(checked.body.name);
  if (!name) return Response.json({ detail: "Enter a business name of 2 to 80 characters, without < or >." }, { status: 422 });
  return createWorkspace(name);
}

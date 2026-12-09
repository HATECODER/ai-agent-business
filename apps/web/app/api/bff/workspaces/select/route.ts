import { NextRequest } from "next/server";

import { UUID_PATTERN } from "@/lib/agent-types";
import { selectWorkspace } from "@/lib/bff";
import { guardedJson } from "@/lib/bff-guard";

export const runtime = "nodejs";

export async function POST(request: NextRequest): Promise<Response> {
  const checked = await guardedJson(request, true);
  if (checked instanceof Response) return checked;
  const workspaceId = checked.body.workspace_id;
  if (typeof workspaceId !== "string" || !UUID_PATTERN.test(workspaceId)) return Response.json({ detail: "Workspace not found." }, { status: 404 });
  return selectWorkspace(workspaceId);
}

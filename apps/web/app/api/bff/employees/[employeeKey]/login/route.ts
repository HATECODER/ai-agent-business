import { NextRequest } from "next/server";

import { UUID_PATTERN } from "@/lib/agent-types";
import { forwardEmployeeLogin } from "@/lib/bff";
import { guardedJson } from "@/lib/bff-guard";
import { EMPLOYEE_KEY_PATTERN } from "@/lib/workspaces";

export const runtime = "nodejs";

/** Link an employee record to a member's login (membership_id), or unlink it (null). */
export async function PUT(request: NextRequest, { params }: { params: Promise<{ employeeKey: string }> }): Promise<Response> {
  const checked = await guardedJson(request, true);
  if (checked instanceof Response) return checked;
  const { employeeKey } = await params;
  const membershipId = checked.body.membership_id;
  if (!EMPLOYEE_KEY_PATTERN.test(employeeKey)) return Response.json({ detail: "Employee not found." }, { status: 404 });
  if (membershipId !== null && (typeof membershipId !== "string" || !UUID_PATTERN.test(membershipId))) {
    return Response.json({ detail: "Choose a member." }, { status: 422 });
  }
  return forwardEmployeeLogin(employeeKey, membershipId);
}

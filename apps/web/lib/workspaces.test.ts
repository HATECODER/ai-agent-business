import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { assignableRoles, INVITE_TOKEN_PATTERN, isRole, parseInvite, parseWorkspaceName } from "./workspaces.ts";

const read = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");
const bff = read("bff.ts");
const guard = read("bff-guard.ts");
const auth0 = read("auth0.ts");
const routes = [
  "../app/api/bff/workspaces/route.ts",
  "../app/api/bff/workspaces/select/route.ts",
  "../app/api/bff/invitations/route.ts",
  "../app/api/bff/invitations/accept/route.ts",
  "../app/api/bff/invitations/[invitationId]/revoke/route.ts",
  "../app/api/bff/members/[membershipId]/role/route.ts",
  "../app/api/bff/members/[membershipId]/revoke/route.ts",
  "../app/api/bff/employees/[employeeKey]/login/route.ts",
].map(read);

test("business names are cleaned and markup is refused", () => {
  assert.equal(parseWorkspaceName("  Nupur   Fashion House "), "Nupur Fashion House");
  for (const bad of ["x", "<b>Shop</b>", "a".repeat(81), "Shop\u0007", 42, null]) assert.equal(parseWorkspaceName(bad), null);
});

test("invites need a real email and a known role; only owners hand out owner", () => {
  assert.deepEqual(parseInvite({ email: " Staff@Shop.Example ", role: "viewer" }), { email: "staff@shop.example", role: "viewer" });
  assert.equal(parseInvite({ email: "staff", role: "viewer" }), null);
  assert.equal(parseInvite({ email: "a@shop.example", role: "superuser" }), null);
  assert.ok(isRole("finance_viewer") && !isRole("root"));
  assert.ok(!assignableRoles(false).includes("owner") && assignableRoles(true).includes("owner"));
  assert.ok(INVITE_TOKEN_PATTERN.test("abcDEF123_-abcDEF123_-") && !INVITE_TOKEN_PATTERN.test("../etc"));
});

test("every workspace and member mutation checks the request origin", () => {
  assert.match(guard, /isTrustedMutationOrigin/);
  for (const route of routes) assert.match(route, /guardedJson\(request, (true|false)\)/);
});

test("the chosen workspace lives in the server-side session and is re-checked against membership", () => {
  assert.match(bff, /bizpilotWorkspace/);
  assert.match(bff, /workspaces\.find\(workspace => workspace\.workspace_id === workspaceId\)/);
  assert.match(bff, /auth0\.updateSession\(/);
  // Every workspace-scoped API call uses the session's workspace, never the configured one directly.
  assert.doesNotMatch(bff.replace(/export function activeWorkspace[\s\S]*?\n}\n/, ""), /config\.workspaceId/);
});

test("sign-in asks for the email claim and lands on the workspace chooser", () => {
  assert.match(auth0, /scope: "openid profile email offline_access"/);
  assert.match(auth0, /signInReturnToPath: "\/start"/);
});

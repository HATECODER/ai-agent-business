import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { auditActor, auditCursor, auditLabel } from "./audit.ts";
import { fetchAllInventory, relayJson } from "./bff-relay.ts";

const label = (event_type: string, action_type: string | null = null, outcome = "succeeded") => auditLabel({ event_type, action_type, outcome });

test("activity is described in plain words and unknown events are never hidden", () => {
  assert.equal(label("action.executed", "adjust_stock"), "Approved: adjust stock");
  assert.equal(label("action.expired", null), "Expired before approval");
  assert.equal(label("workflow_rule.updated", null, "disabled"), "Workflow rule turned off");
  assert.equal(label("member.role_changed.finance_viewer"), "Role changed to finance viewer");
  assert.equal(label("future.event"), "future.event");
});

test("the actor falls back to a role when the email is not shared", () => {
  assert.equal(auditActor({ is_you: true, actor_email: "a@shop.example", actor_role: "owner" }), "You");
  assert.equal(auditActor({ is_you: false, actor_email: "a@shop.example", actor_role: "owner" }), "a@shop.example");
  assert.equal(auditActor({ is_you: false, actor_email: null, actor_role: "admin" }), "Admin");
  assert.equal(auditActor({ is_you: false, actor_email: null, actor_role: null }), "Team member");
});

test("only a well-formed cursor reaches the API", () => {
  const id = "10000000-0000-0000-0000-000000000001";
  assert.equal(auditCursor(id), id);
  for (const bad of [undefined, "", `${id}&limit=1`, [id, id], "../members"]) assert.equal(auditCursor(bad), null);
});

test("a 204 from the API is passed on instead of becoming an error", async () => {
  const empty = await relayJson(new Response(null, { status: 204 }));
  assert.equal(empty.status, 204);
  assert.equal(empty.body, null);
  const conflict = await relayJson(Response.json({ detail: "No" }, { status: 409 }));
  assert.equal(conflict.status, 409);
  assert.deepEqual(await conflict.json(), { detail: "No" });
  assert.match(readFileSync(new URL("bff.ts", import.meta.url), "utf8"), /async function forwardJson[\s\S]*?return await relayJson\(upstream\);/);
});

test("inventory is read to the last page, and a failed page is reported", async () => {
  const paths: string[] = [];
  const pages = [{ items: [1, 2], next_cursor: "a" }, { items: [3], next_cursor: null }];
  const all = await fetchAllInventory(async path => { paths.push(path); return Response.json(pages[paths.length - 1]); });
  assert.deepEqual(await all.json(), { items: [1, 2, 3], next_cursor: null, limit: 100 });
  assert.deepEqual(paths, ["/api/v1/inventory?limit=100", "/api/v1/inventory?limit=100&after=a"]);

  let calls = 0;
  const failed = await fetchAllInventory(async () => (calls += 1) === 1 ? Response.json(pages[0]) : new Response(null, { status: 503 }));
  assert.equal(failed.status, 503);
  const cut = await fetchAllInventory(async () => Response.json(pages[0]), 2);
  assert.equal(((await cut.json()) as { next_cursor: string }).next_cursor, "a");
});

import assert from "node:assert/strict";
import test from "node:test";

import { byAgent, expiryLabel } from "./approvals.ts";
import type { AgentProposal } from "./agent-types.ts";
import { GO_KEYS, isTypingTarget, rankCommands } from "./commands.ts";

const commands = [
  { id: "dashboard", label: "Dashboard", group: "Go to" },
  { id: "invoices", label: "Invoices", group: "Go to", keywords: "payment bakī taka" },
  { id: "inventory", label: "Inventory", group: "Go to", keywords: "stock" },
  { id: "theme", label: "Switch theme", group: "Actions", keywords: "dark light" },
];

test("palette ranks prefix matches first and needs every word", () => {
  assert.deepEqual(rankCommands("in", commands).map(c => c.id), ["invoices", "inventory"]);
  assert.deepEqual(rankCommands("stock", commands).map(c => c.id), ["inventory"]);
  assert.deepEqual(rankCommands("dark", commands).map(c => c.id), ["theme"]);
  assert.deepEqual(rankCommands("inv zzz", commands), []);
  assert.equal(rankCommands("  ", commands).length, commands.length);
});

test("go-to shortcuts point at app pages and never fire inside text fields", () => {
  for (const path of Object.values(GO_KEYS)) assert.match(path, /^\/[a-z]+$/);
  assert.equal(isTypingTarget("INPUT", false), true);
  assert.equal(isTypingTarget("DIV", true), true);
  assert.equal(isTypingTarget("BUTTON", false), false);
});

const proposal = (id: string, agent: string, created: string) => ({ id, agent_id: agent, action_type: "create_task", payload: {}, status: "pending", created_at: created, expires_at: "", result: null }) as AgentProposal;

test("approvals group by agent, oldest first, with a plain expiry label", () => {
  const groups = byAgent([proposal("2", "finance", "2026-11-02"), proposal("1", "inventory", "2026-11-01"), proposal("3", "inventory", "2026-11-03")]);
  assert.deepEqual(groups.map(g => [g.agentId, g.items.map(i => i.id)]), [["inventory", ["1", "3"]], ["finance", ["2"]]]);
  const now = new Date("2026-11-01T00:00:00Z");
  assert.equal(expiryLabel("2026-11-04T01:00:00Z", now), "Expires in 3 days");
  assert.equal(expiryLabel("2026-11-01T05:00:00Z", now), "Expires in 5 hours");
  assert.equal(expiryLabel("2026-10-31T00:00:00Z", now), "Expired");
  assert.equal(expiryLabel("not a date", now), "");
});

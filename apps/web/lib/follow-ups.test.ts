import assert from "node:assert/strict";
import test from "node:test";

import { followUpCall, followUpHref } from "./follow-ups.ts";

test("a follow-up opens the page it is about", () => {
  assert.equal(followUpHref({ ticket_key: "HT-0A1B2C3D", quote_key: null, lead_key: "LD-A1" }), "/inbox/HT-0A1B2C3D");
  assert.equal(followUpHref({ ticket_key: null, quote_key: "Q-2026-0001", lead_key: "LD-A1" }), "/quotations/Q-2026-0001");
  assert.equal(followUpHref({ ticket_key: null, quote_key: null, lead_key: "LD-A1" }), "/leads/LD-A1");
});

test("only the two known actions go on", () => {
  assert.equal(followUpCall("LD-A1B2", "draft")?.path, "/api/v1/next-actions/LD-A1B2/draft");
  assert.deepEqual(followUpCall("CUST-001", "dismiss"), { path: "/api/v1/next-actions/CUST-001/dismiss", body: { reason: "" } });
  for (const [subject, action] of [["LD-A1B2", "send"], ["../members", "draft"], ["", "dismiss"]]) assert.equal(followUpCall(subject, action), null);
});

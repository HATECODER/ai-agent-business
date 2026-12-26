import assert from "node:assert/strict";
import test from "node:test";

import { minutesText, ticketCall, ticketState } from "./inbox.ts";

test("waiting time reads naturally", () => {
  assert.deepEqual([0, 5, 60, 125, 700, 4000].map(minutesText), ["under a minute", "5 min", "1 h", "2 h 5 min", "11 h", "2 days"]);
  assert.equal(ticketState({ status: "assigned", needs_reply: false, waiting_minutes: 5 }), "Replied");
  assert.equal(ticketState({ status: "resolved", needs_reply: true, waiting_minutes: 5 }), "Resolved");
});

test("only known actions on well-formed tickets go on, with only the message", () => {
  assert.deepEqual(ticketCall("HT-0A1B2C3D", "reply", { message: " hi ", role: "agent" }), { path: "/api/v1/inbox/HT-0A1B2C3D/reply", body: { message: "hi" } });
  assert.deepEqual(ticketCall("HT-0A1B2C3D", "resolve", { x: 1 }), { path: "/api/v1/inbox/HT-0A1B2C3D/resolve", body: undefined });
  for (const [key, action, message] of [["HT-1", "reply", "hi"], ["HT-0A1B2C3D", "delete", "hi"], ["HT-0A1B2C3D", "reply", " "], ["HT-0A1B2C3D", "reply", "x".repeat(1001)]]) {
    assert.equal(ticketCall(key, action, { message }), null);
  }
});

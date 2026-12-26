import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { LEAD_KEY_PATTERN, eventName, parseContact, parseLead, parseLeadChange, phoneText, pipeline, timelineCursor, type Lead } from "./leads.ts";

const read = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");

test("a new lead is trimmed, bounded and limited to known fields", () => {
  const lead = parseLead({ name: " Mina ", source: "phone", expected_value_bdt: 1500, tenant_id: "x" });
  assert.deepEqual(lead, { name: "Mina", phone: null, source: "phone", interest: "", expected_value_bdt: 1500, customer_key: null });
  assert.equal(parseLead({ name: "M", source: "phone" }), null);
  assert.equal(parseLead({ name: "Mina", source: "telepathy" }), null);
  assert.equal(parseLead({ name: "Mina", source: "phone", expected_value_bdt: 1.5 }), null);
  assert.equal(parseLead({ name: "Mina", source: "phone", interest: "x".repeat(201) }), null);
});

test("a change needs the version it was based on and something to change", () => {
  assert.deepEqual(parseLeadChange({ record_version: 2, status: "won" }),
    { record_version: 2, status: "won", next_follow_up_on: null, assign_to_me: false, lost_reason: "" });
  assert.equal(parseLeadChange({ record_version: 2 }), null);
  assert.equal(parseLeadChange({ status: "won" }), null);
  assert.equal(parseLeadChange({ record_version: 1, next_follow_up_on: "tomorrow" }), null);
  assert.ok(parseLeadChange({ record_version: 1, assign_to_me: true }));
});

test("contact notes and lead keys are checked before the API is called", () => {
  assert.deepEqual(parseContact({ kind: "call", note: " rang twice " }), { kind: "call", note: "rang twice" });
  assert.equal(parseContact({ kind: "sms_blast", note: "hello" }), null);
  assert.equal(parseContact({ kind: "note", note: " " }), null);
  assert.ok(LEAD_KEY_PATTERN.test("LD-1A2B3C4D"));
  assert.ok(!LEAD_KEY_PATTERN.test("LD-1/../../members"));
  assert.match(read("../app/api/bff/leads/[leadKey]/[action]/route.ts"), /guardedJson/);
});

test("only a cursor the API could have made is passed on", () => {
  assert.ok(timelineCursor("2026-11-01T00:00:00+06:00~order:ORD-1"));
  for (const bad of [undefined, "", "2026-11-01", "x~y&limit=9", ["a", "b"]]) assert.equal(timelineCursor(bad), null);
});

test("the pipeline keeps every status column and the API's order", () => {
  const lead = (lead_key: string, status: string) => ({ lead_key, status }) as Lead;
  const columns = pipeline([lead("LD-B", "new"), lead("LD-A", "new"), lead("LD-C", "won")]);
  assert.deepEqual(columns.map(c => c.status), ["new", "contacted", "qualified", "quoted", "won", "lost"]);
  assert.deepEqual(columns[0].leads.map(l => l.lead_key), ["LD-B", "LD-A"]);
});

test("a hidden phone shows only its last digits, and unknown events keep their name", () => {
  assert.equal(phoneText({ phone: null, phone_last4: "5678" }), "••• 5678");
  assert.equal(eventName("order_delivered"), "Order delivered");
  assert.equal(eventName("quotation_request"), "Quotation request");
});

test("the score is shown as the API sent it, never computed in the browser", () => {
  const sheet = read("../components/LeadSheet.tsx");
  assert.match(sheet, /lead\.reasons\.map/);
  assert.doesNotMatch(sheet, /reduce\(/);
});

import assert from "node:assert/strict";
import { test } from "node:test";

import type { AgentProposal, AppointmentsView, InvoiceList } from "./agent-types.ts";
import { collections, dayPlan, greeting, pendingFirst, percent, stockHealth } from "./dashboard.ts";
import type { InventoryItem } from "./inventory.ts";

function item(sku: string, quantity: number, threshold: number): InventoryItem {
  return { product_name: sku, variant_name: "", sku, location_code: "MAIN", location_name: "Main", quantity, low_stock_threshold: threshold, observed_at: "2026-11-01T00:00:00Z" } as InventoryItem;
}

test("stock health counts rows and lists out-of-stock items first", () => {
  const health = stockHealth([item("A", 20, 5), item("B", 3, 5), item("C", 0, 4), item("D", 1, 10)]);
  assert.deepEqual([health.total, health.inStock, health.low, health.out], [4, 1, 2, 1]);
  assert.deepEqual(health.attention.map(i => i.sku), ["C", "D", "B"]);
});

test("collections sums only what the API returned and sorts biggest debts first", () => {
  const list: InvoiceList = { reference_date: "2026-11-01", invoices: [
    { invoice_number: "1", order_key: "O1", order_date: "", status: "", customer_key: "c1", total_bdt: 1000, received_bdt: 1000, outstanding_bdt: 0 },
    { invoice_number: "2", order_key: "O2", order_date: "", status: "", customer_key: "c2", total_bdt: 800, received_bdt: 300, outstanding_bdt: 500 },
    { invoice_number: "3", order_key: "O3", order_date: "", status: "", customer_key: "c3", total_bdt: 1200, received_bdt: 0, outstanding_bdt: 1200 },
  ] };
  const result = collections(list);
  assert.equal(result.invoiced, 3000);
  assert.equal(result.received, 1300);
  assert.equal(result.outstanding, 1700);
  assert.equal(result.unpaidCount, 2);
  assert.deepEqual(result.unpaid.map(r => r.order_key), ["O3", "O2"]);
});

test("day plan keeps booked appointments on the reference date in time order", () => {
  const row = (key: string, date: string, time: string, status: "booked" | "cancelled" = "booked") =>
    ({ appointment_key: key, date, weekday: "", time, end_time: "", service: "", service_key: "", customer: "", customer_key: null, status, note: "" });
  const view: AppointmentsView = { reference_date: "2026-11-01", shop_hours: "", services: [], appointments: [
    row("A", "2026-11-01", "15:00"), row("B", "2026-11-01", "10:00"), row("C", "2026-11-01", "11:00", "cancelled"), row("D", "2026-11-02", "09:00"),
  ] };
  const plan = dayPlan(view);
  assert.deepEqual(plan.booked.map(r => r.appointment_key), ["B", "A"]);
  assert.equal(plan.upcoming, 1);
});

test("pending proposals: oldest first, other statuses dropped", () => {
  const p = (id: string, created: string, status: AgentProposal["status"] = "pending") =>
    ({ id, agent_id: "x", action_type: "create_task", payload: {}, status, created_at: created, expires_at: "", result: null }) as AgentProposal;
  assert.deepEqual(pendingFirst([p("b", "2026-11-02"), p("a", "2026-11-01"), p("c", "2026-10-01", "succeeded")]).map(x => x.id), ["a", "b"]);
});

test("greeting follows Dhaka hours and percent is safe for zero", () => {
  assert.equal(greeting(8).en, "Good morning");
  assert.equal(greeting(14).bn, "শুভ দুপুর");
  assert.equal(greeting(23).en, "Hello");
  assert.equal(percent(1, 0), 0);
  assert.equal(percent(1300, 3000), 43);
});

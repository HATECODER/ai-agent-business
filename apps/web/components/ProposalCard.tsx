"use client";

import { useState } from "react";

import type { AgentProposal } from "@/lib/agent-types";
import { ACTION_LABELS, bdt } from "@/lib/agent-types";
import { money } from "@/lib/quotations";
import { detail as errorText, send } from "@/lib/send";
import { Check, ShieldCheck, X } from "lucide-react";
import { useToast } from "./ui/Toast";

const WORKFLOW_NAMES: Record<string, string> = {
  low_stock_task: "Low stock → restock task",
  unpaid_reminder: "Unpaid order → payment reminder draft",
  inactive_winback: "Inactive customers → win-back campaign draft",
  daily_follow_ups: "Today's follow-ups → message drafts",
};

const STOCK_REASON_LABELS: Record<string, string> = {
  restock_received: "Restock received",
  customer_return: "Customer return",
  damaged: "Damaged",
  lost: "Lost or missing",
  count_correction: "Stock count correction",
};

const TASK_CHANGE_LABELS: Record<string, string> = {
  complete: "Mark as completed",
  start: "Mark as in progress",
  reassign: "Reassign",
  reschedule: "Change due date",
};

function dueText(value: unknown): string {
  return typeof value === "string" && value ? `Due: ${value}` : "No due date";
}

function proposalSummary(proposal: AgentProposal): { title: string; detail: string } {
  const payload = proposal.payload;
  const title = typeof payload.title === "string" ? payload.title : ACTION_LABELS[proposal.action_type];
  if (proposal.action_type === "create_task") {
    const owner = typeof payload.assignee === "string" && payload.assignee ? payload.assignee : "Unassigned";
    return { title, detail: `Priority: ${String(payload.priority ?? "medium")} · Category: ${String(payload.category ?? "general")}
Assignee: ${owner} · ${dueText(payload.due_date)}` };
  }
  if (proposal.action_type === "draft_purchase_order") {
    const lines = Array.isArray(payload.lines) ? payload.lines as { sku?: unknown; quantity?: unknown; unit_cost_minor?: unknown }[] : [];
    const body = lines.map(line => {
      const quantity = Number(line.quantity ?? 0);
      const cost = Number(line.unit_cost_minor ?? 0);
      return `${String(line.sku ?? "")} × ${quantity} @ ${bdt(cost)} = ${bdt(quantity * cost)}`;
    }).join("\n");
    return {
      title: `${String(payload.supplier_name || payload.supplier_key || "Supplier")} · ${lines.length} lines`,
      detail: `${body}\nTotal: ${bdt(Number(payload.total_minor ?? 0))}${payload.note ? `\nNote: ${String(payload.note)}` : ""}\nDraft only: never sent to the supplier or paid.`,
    };
  }
  if (proposal.action_type === "apply_inventory_import") {
    const prices = Number(payload.price_differences ?? 0);
    const priceNote = prices ? `\n${prices} row${prices === 1 ? "" : "s"} show a different price: import never changes prices.` : "";
    return {
      title: `${String(payload.filename ?? "CSV file")} · ${Number(payload.new_rows ?? 0)} new, ${Number(payload.change_rows ?? 0)} changed`,
      detail: `New SKUs are added. Existing items get the file's quantity and low-stock threshold; names and prices stay as they are.
${Number(payload.unchanged_rows ?? 0)} unchanged rows are skipped.${priceNote}
Stock is checked again on approval. If anything changed since the preview, nothing is applied.`,
    };
  }
  if (proposal.action_type === "request_leave") {
    const days = Number(payload.days ?? 0);
    return {
      title: `${String(payload.employee_name || payload.employee_key || "Employee")} · ${String(payload.leave_type ?? "")} leave · ${days} day${days === 1 ? "" : "s"}`,
      detail: `${String(payload.start_date ?? "")}${payload.end_date && payload.end_date !== payload.start_date ? ` to ${String(payload.end_date)}` : ""}${payload.reason ? `
Reason: ${String(payload.reason)}` : ""}
Owner or admin approval. Balance and overlaps are checked again on approval.`,
    };
  }
  if (proposal.action_type === "record_payment") {
    const amount = Number(payload.amount_minor ?? 0);
    const owed = Number(payload.outstanding_before_minor ?? 0);
    return {
      title: `${String(payload.order_key ?? "Order")}${payload.customer_key ? ` · ${String(payload.customer_key)}` : ""} · ${bdt(amount)}`,
      detail: `Received by ${String(payload.method ?? "")} on ${String(payload.paid_on ?? "")}\nOwed ${bdt(owed)} → ${bdt(owed - amount)} after recording${payload.note ? `\nNote: ${String(payload.note)}` : ""}\nRecords only: no money moves. Owner or admin approval.`,
    };
  }
  if (proposal.action_type === "book_appointment") {
    const who = payload.customer_key ? `${String(payload.customer_key)}` : String(payload.customer_name ?? "");
    return {
      title: `${String(payload.service_name || payload.service_key || "Appointment")} · ${who}`,
      detail: `${String(payload.day ?? "")} at ${String(payload.start_time ?? "")} · ${Number(payload.duration_minutes ?? 0)} minutes${payload.note ? `
Note: ${String(payload.note)}` : ""}
The customer is not messaged by BizPilot.`,
    };
  }
  if (proposal.action_type === "change_appointment") {
    const moving = payload.change === "reschedule";
    return {
      title: `${String(payload.appointment_key ?? "Appointment")} · ${String(payload.customer_name ?? "")}`,
      detail: `${moving ? `Reschedule to ${String(payload.day ?? "")} at ${String(payload.start_time ?? "")}` : "Cancel this appointment"}${payload.service_name ? ` · ${String(payload.service_name)}` : ""}
The customer is not messaged by BizPilot.`,
    };
  }
  if (proposal.action_type === "set_workflow_rule") {
    const params = (payload.params ?? {}) as Record<string, unknown>;
    const setting = Object.entries(params).map(([key, value]) => `${key.replace("_", " ")}: ${String(value)}`).join(", ");
    return {
      title: WORKFLOW_NAMES[String(payload.rule_type)] ?? String(payload.rule_type ?? "Workflow rule"),
      detail: `${payload.enabled ? "Switch on" : "Switch off"}${setting ? ` · ${setting}` : ""}
Runs only when you click Run now; results are proposals.`,
    };
  }
  if (proposal.action_type === "adjust_stock") {
    const before = Number(payload.quantity_before ?? 0);
    const change = Number(payload.quantity_change ?? 0);
    return {
      title: `${String(payload.sku ?? "Stock")}${payload.location ? ` · ${String(payload.location)}` : ""}`,
      detail: `${STOCK_REASON_LABELS[String(payload.reason)] ?? String(payload.reason ?? "")}: ${change > 0 ? "+" : ""}${change} units
Stock ${before} → ${before + change}${payload.note ? `
Note: ${String(payload.note)}` : ""}`,
    };
  }
  if (proposal.action_type === "update_task") {
    const change = String(payload.change ?? "");
    const what = change === "reassign" ? ` → ${String(payload.assignee ?? "")}`
      : change === "reschedule" ? ` → ${String(payload.due_date ?? "")}` : "";
    return {
      title: `${String(payload.task_key ?? "Task")}${payload.task_title ? ` · ${String(payload.task_title)}` : ""}`,
      detail: `${TASK_CHANGE_LABELS[change] ?? change}${what}`,
    };
  }
  if (proposal.action_type === "update_lead") {
    const changes = [
      payload.status ? `Status: ${String(payload.status)}${payload.lost_reason ? ` (${String(payload.lost_reason)})` : ""}` : "",
      payload.next_follow_up_on ? `Follow up on ${String(payload.next_follow_up_on)}` : "",
      payload.owner_membership_id ? "Assign to the member who asked" : "",
    ].filter(Boolean).join("\n");
    return {
      title: `${String(payload.lead_key ?? "Lead")}${payload.lead_name ? ` · ${String(payload.lead_name)}` : ""}`,
      detail: `${changes}\nThe customer is not messaged by BizPilot.`,
    };
  }
  if (proposal.action_type === "draft_quotation") {
    const lines = Array.isArray(payload.lines) ? payload.lines as { product?: unknown; sku?: unknown; quantity?: unknown; unit_price_minor?: unknown }[] : [];
    const discount = Number(payload.discount_minor ?? 0);
    const body = lines.map(line => `${String(line.product || line.sku)} × ${Number(line.quantity ?? 0)} @ ${money(Number(line.unit_price_minor ?? 0))}`).join("\n");
    return {
      title: `${String(payload.customer_name ?? "")} · ${money(Number(payload.total_minor ?? 0))}`,
      detail: `${body}${discount ? `\nSubtotal: ${money(Number(payload.subtotal_minor ?? 0))}\nDiscount: −${money(discount)}` : ""}\nTotal: ${money(Number(payload.total_minor ?? 0))}
Valid until ${String(payload.valid_until ?? "")}${payload.note ? `\nNote: ${String(payload.note)}` : ""}
Prices are checked again on approval. Nothing is sent to the customer.`,
    };
  }
  if (proposal.action_type === "convert_quotation") {
    return {
      title: `${String(payload.quote_key ?? "Quotation")}${payload.customer_name ? ` · ${String(payload.customer_name)}` : ""}${payload.total_minor ? ` · ${money(Number(payload.total_minor))}` : ""}`,
      detail: "Makes one confirmed order with the quoted prices and marks the lead as won.\nStock is not reserved or reduced, and no payment is recorded.",
    };
  }
  const linkNote = typeof payload.pay_link_order_key === "string" && payload.pay_link_order_key
    ? `\n\nOn approval, [pay link] becomes a secure pay page for ${payload.pay_link_order_key} (bKash, Nagad, cash on delivery).`
    : "";
  return { title, detail: `${String(payload.kind ?? "draft")}${payload.channel ? ` · ${String(payload.channel)}` : ""}\n\n${String(payload.body ?? "")}${linkNote}` };
}

function importResult(result: Record<string, unknown> | null): string {
  const count = (key: string) => Number(result?.[key] ?? 0);
  return `Imported: ${count("variants_created")} new SKUs, ${count("balances_created") + count("balances_updated")} stock rows set, ${count("movements")} stock movements recorded.`;
}

/** Only whoever approves can give a discount. The API replaces the proposal, so what is approved is what is shown. */
function DiscountForm({ proposal, onChange }: { proposal: AgentProposal; onChange: (next: AgentProposal) => void }) {
  const [value, setValue] = useState(String(Number(proposal.payload.discount_minor ?? 0) / 100));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function apply() {
    setBusy(true); setError("");
    const result = await send(`/api/bff/quotations/proposals/${proposal.id}/discount`, "POST", { discount_bdt: value.trim() === "" ? 0 : Number(value) });
    setBusy(false);
    if (result.ok) onChange(result.payload as unknown as AgentProposal); else setError(errorText(result.payload, "The discount was not applied."));
  }
  return <div className="quote-discount">
    <label>Discount (taka)<input type="number" min={0} step={1} inputMode="numeric" value={value} onChange={event => setValue(event.target.value)} /></label>
    <button type="button" className="secondary-button" disabled={busy} onClick={apply}>Apply discount</button>
    {error && <p className="proposal-error" role="alert">{error}</p>}
  </div>;
}

/** Fired on window after any approve/reject, so counters (the sidebar badge) refresh. */
export const PROPOSAL_DECIDED = "bizpilot:proposal-decided";

export function ProposalCard({ initial, canApprove }: { initial: AgentProposal; canApprove: boolean }) {
  const [proposal, setProposal] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const toast = useToast();
  const summary = proposalSummary(proposal);

  async function decide(decision: "approve" | "reject") {
    setBusy(true); setError("");
    try {
      const response = await fetch(`/api/bff/proposals/${proposal.id}/${decision}`, { method: "POST", credentials: "same-origin" });
      const payload = await response.json() as AgentProposal | { detail?: string };
      if (!response.ok || !("status" in payload)) {
        setError("detail" in payload && payload.detail ? payload.detail : "Decision failed.");
        return;
      }
      setProposal(payload);
      window.dispatchEvent(new Event(PROPOSAL_DECIDED));
      toast(payload.status === "succeeded"
        ? { title: "Approved", description: summary.title }
        : payload.status === "rejected" ? { tone: "info", title: "Rejected", description: "Nothing was changed." }
        : { tone: "error", title: "Not applied", description: "The change could not be applied." });
    } catch { setError("Decision failed."); } finally { setBusy(false); }
  }

  return <div className={`proposal-card ${proposal.status}`}>
    <div className="proposal-card-head">
      <span className="eyebrow proposal-eyebrow"><ShieldCheck size={14} aria-hidden="true" />{ACTION_LABELS[proposal.action_type]}{proposal.status === "pending" ? " · waiting for approval" : ""}</span>
      <span className={`status-pill ${proposal.status}`}>{proposal.status}</span>
    </div>
    <strong>{summary.title}</strong>
    <pre className="proposal-body">{summary.detail}</pre>
    {proposal.status === "succeeded" && <p className="proposal-done">Approved and saved. {proposal.action_type === "save_draft" ? "It is a draft only; nothing was sent or published." : proposal.action_type === "update_task" ? "The task was updated." : proposal.action_type === "adjust_stock" ? "Stock was updated and the change was recorded." : proposal.action_type === "set_workflow_rule" ? "The rule was saved." : proposal.action_type === "draft_purchase_order" ? "Saved in Purchases as a draft. Nothing was sent or paid." : proposal.action_type === "book_appointment" ? "Booked. See it on the Appointments page." : proposal.action_type === "change_appointment" ? "The appointment was updated." : proposal.action_type === "record_payment" ? "Payment recorded. The invoice and unpaid list are updated." : proposal.action_type === "request_leave" ? "Leave approved and saved." : proposal.action_type === "apply_inventory_import" ? importResult(proposal.result) : proposal.action_type === "update_lead" ? "The lead was updated." : proposal.action_type === "convert_quotation" ? `Order ${String(proposal.result?.order_key ?? "")} was made.` : ""}{proposal.action_type === "draft_quotation" && <a href={`/quotations/${String(proposal.result?.quote_key ?? "")}`}>Open {String(proposal.result?.quote_key ?? "the quotation")} to share it</a>}</p>}
    {proposal.status === "rejected" && <p className="proposal-done">Rejected. Nothing was changed.</p>}
    {error && <p className="proposal-error" role="alert">{error}</p>}
    {proposal.status === "pending" && canApprove && proposal.action_type === "draft_quotation" && <DiscountForm key={proposal.id} proposal={proposal} onChange={setProposal} />}
    {proposal.status === "pending" && (canApprove
      ? <div className="proposal-actions">
          <button type="button" className="primary-button" disabled={busy} onClick={() => decide("approve")}><Check size={16} aria-hidden="true" />Approve</button>
          <button type="button" className="secondary-button" disabled={busy} onClick={() => decide("reject")}><X size={16} aria-hidden="true" />Reject</button>
        </div>
      : <p className="proposal-done">An owner or manager must approve this.</p>)}
  </div>;
}

"use client";

import { useState } from "react";

import type { AgentProposal } from "@/lib/agent-types";
import type { PaymentClaim } from "@/lib/pay";
import { ProposalCard } from "./ProposalCard";

const taka = (value: number) => `BDT ${value.toLocaleString("en-US")}`;
const METHOD = { bkash: "bKash", nagad: "Nagad", cod: "Cash on delivery" } as const;

/** Customers' reports from pay links. Nothing is recorded until an owner approves a card. */
export function PaymentClaims({ claims, canRecord }: { claims: PaymentClaim[]; canRecord: boolean }) {
  const [cards, setCards] = useState<Record<string, AgentProposal>>({});
  const [closed, setClosed] = useState<string[]>([]);
  const [error, setError] = useState("");
  const open = claims.filter(claim => !closed.includes(claim.id));
  if (open.length === 0) return null;

  async function decide(claim: PaymentClaim, decision: "propose" | "dismiss") {
    setError("");
    try {
      const response = await fetch(`/api/bff/payment-claims/${encodeURIComponent(claim.id)}/${decision}`, { method: "POST", credentials: "same-origin" });
      const payload = (await response.json()) as AgentProposal | { detail?: string; status?: string };
      if (!response.ok) { setError("detail" in payload && payload.detail ? payload.detail : "That did not work. Try again."); return; }
      if (decision === "dismiss") setClosed(ids => [...ids, claim.id]);
      else if ("action_type" in payload) setCards(current => ({ ...current, [claim.id]: payload }));
    } catch { setError("That did not work. Try again."); }
  }

  return <section className="panel purchase-section" aria-label="Payment reports from customers">
    <h2>Payment reports from customers ({open.length})</h2>
    <p className="answer-meta">Check each transaction ID in your own bKash or Nagad statement before you approve. BizPilot cannot confirm a payment.</p>
    {error && <p className="notice error" role="alert">{error}</p>}
    <div className="claim-list">{open.map(claim => <div key={claim.id} className="claim-row">
      <strong>{claim.order_key} · {claim.customer_key} · {METHOD[claim.method]}</strong>
      <span>{claim.method === "cod"
        ? `Will pay ${taka(claim.amount_bdt)} in cash on delivery.`
        : `Says they paid ${taka(claim.amount_bdt)} · TrxID ${claim.trx_id} · sender number ending ${claim.sender_last3}`}
        {" "}· {claim.created_at.slice(0, 16).replace("T", " ")}</span>
      {cards[claim.id]
        ? <ProposalCard initial={cards[claim.id]} canApprove={canRecord} />
        : canRecord && <div className="proposal-actions">
            {claim.method !== "cod" && claim.outstanding_bdt > 0 && <button type="button" className="primary-button" onClick={() => decide(claim, "propose")}>Record payment…</button>}
            <button type="button" className="secondary-button" onClick={() => decide(claim, "dismiss")}>{claim.method === "cod" ? "Noted" : "Dismiss"}</button>
          </div>}
    </div>)}</div>
  </section>;
}

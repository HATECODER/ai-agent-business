import re
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import pytest

from backend.app.actions import ACTION_APPROVAL_PERMISSION, ProposalRejected, validate_payload
from backend.app.ai.model import ModelReply, ToolCall
from backend.app.business_facts import StockMovement
from backend.tests.test_agents import ITEMS, MemoryProposals, ScriptedModel, run, services

BLUE_M = next(i for i in ITEMS if i.sku == "BP-KUR-BLU-M")    # 0 in stock
BLACK_M = next(i for i in ITEMS if i.sku == "BP-TS-BLK-M")    # 3 in stock


def payload(**overrides):
    base = {"inventory_id": str(BLACK_M.inventory_id), "sku": "BP-TS-BLK-M",
            "quantity_before": 3, "quantity_change": 10, "reason": "restock_received"}
    return {**base, **overrides}


def tool_result(model):
    return model.requests[1].messages[-1]["content"]


def propose(args, store=None):
    store = store or MemoryProposals()
    model = ScriptedModel(
        ModelReply(tool_calls=(ToolCall("c1", "propose_stock_adjustment", args),)),
        ModelReply(content="Proposed."),
    )
    reply = run("inventory", "stock update", model, services(store))
    return reply, model


def test_payload_rules():
    assert validate_payload("adjust_stock", payload())["quantity_change"] == 10
    for bad in (
        payload(quantity_change=0),
        payload(quantity_change=-4),                         # below zero
        payload(reason="restock_received", quantity_change=-1),
        payload(reason="damaged", quantity_change=2),
        payload(quantity_change=10_001),
        payload(reason="price_change"),
        payload(inventory_id="not-a-uuid"),
    ):
        with pytest.raises(ProposalRejected):
            validate_payload("adjust_stock", bad)


def test_restock_proposal_binds_current_stock_and_does_not_change_it():
    reply, model = propose({"product": "BP-KUR-BLU-M", "reason": "restock_received",
                            "quantity_change": 10, "note": "Supplier invoice 42"})
    p = reply.proposals[0].payload
    assert p["sku"] == "BP-KUR-BLU-M" and p["quantity_before"] == 0 and p["quantity_change"] == 10
    assert p["inventory_id"] == str(BLUE_M.inventory_id) and p["note"] == "Supplier invoice 42"
    assert '"quantity_after_if_approved": 10' in tool_result(model)
    assert BLUE_M.quantity == 0  # proposing never changes stock


def test_count_and_damage_are_computed_by_the_server():
    reply, _ = propose({"product": "BP-TS-BLK-M", "reason": "count_correction", "counted_quantity": 1})
    assert reply.proposals[0].payload["quantity_change"] == -2
    reply, _ = propose({"product": "bp-ts-blk-m", "reason": "damaged", "quantity_change": 2})
    assert reply.proposals[0].payload["quantity_change"] == -2
    reply, model = propose({"product": "BP-TS-BLK-M", "reason": "count_correction", "counted_quantity": 3})
    assert reply.proposals == [] and "no change needed" in tool_result(model)


def test_ambiguous_or_impossible_adjustments_are_sent_back():
    reply, model = propose({"product": "T-shirt", "reason": "restock_received", "quantity_change": 5})
    assert reply.proposals == [] and "candidates" in tool_result(model)
    reply, model = propose({"product": "BP-TS-BLK-M", "reason": "lost", "quantity_change": 9})
    assert reply.proposals == [] and "invalid fields" in tool_result(model)


def test_stock_history_tool():
    move = StockMovement(occurred_at=datetime(2026, 11, 1, tzinfo=timezone.utc), sku="BP-TS-BLK-M",
                         location="Dhaka Main", quantity_before=5, quantity_change=-2,
                         quantity_after=3, reason="Damaged: water", via_agent=True)
    svc = replace(services(), stock_history=lambda _a, sku, _n: [move] if sku == "BP-TS-BLK-M" else [])
    model = ScriptedModel(
        ModelReply(tool_calls=(ToolCall("c1", "stock_history", {"product": "BP-TS-BLK-M"}),)),
        ModelReply(content="2 were damaged."),
    )
    reply = run("inventory", "Why did Black M stock drop?", model, svc)
    assert "Damaged: water" in tool_result(model)
    assert reply.sources[0].value == "Stock history: BP-TS-BLK-M, 1 movements"


def test_web_approval_map_matches_the_api():
    source = (Path(__file__).resolve().parents[2] / "apps" / "web" / "lib" / "agent-types.ts").read_text(encoding="utf-8")
    block = source.split("APPROVAL_PERMISSION: Record<ProposalAction, string> = {", 1)[1].split("};", 1)[0]
    web = dict(re.findall(r'(\w+): "([\w.]+)"', block))
    assert web == {action: permission.value for action, permission in ACTION_APPROVAL_PERMISSION.items()}

"""Live smoke test: every working agent against the real configured model.

Data comes from the synthetic November fixture CSVs held in memory. No database
is touched and nothing is written. Each case checks that the expected numbers or
keys appear in the answer and that the answer language matches.

Usage:  python -m scripts.agent_live_smoke [--only inventory,finance]
        python -m scripts.agent_live_smoke --cases evals/agent_final_cases.json --output report.json
Needs BIZPILOT_AI_MODE=gemini and GEMINI_API_KEY in the environment or .env. The report holds
case results and answers on synthetic data only: never keys, URLs or real customer data.
"""

from __future__ import annotations

import argparse
from collections import Counter
import csv
import json
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from dotenv import load_dotenv

from backend.app.actions import Proposal, validate_payload
from backend.app.agents.registry import AGENTS_BY_ID
from backend.app.agents.tools import AgentServices
from backend.app.ai.language import detect_language
from backend.app.ai.model import model_from_environment
from backend.app.ai.policy import RunLimits, blocked_action
from backend.app.ai.assistant import ASSISTANT_ID, run_assistant
from backend.app.ai.runtime import AgentRunFailed, build_context, run_agent
from backend.app.authorization import MerchantRole, TenantAuthority
from backend.app.business_facts import (
    AttentionTask,
    AttentionTaskSummary,
    CustomerEvent,
    CustomerTimeline,
    CustomerValue,
    CustomerValueSummary,
    FinanceSummary,
    InactiveCustomerSummary,
    PeriodSummary,
    ProductSalesRow,
    ProductSalesSummary,
    SlowMover,
    UnpaidOrder,
    UnpaidOrderSummary,
)
from backend.app.business_profile import BusinessProfile
from backend.app.leads import Lead, LeadDetail, LeadList, LeadSignals, score_lead
from backend.app.quotations import QuotationRejected, build_payload
from backend.app.inbox import InboxView, Ticket
from backend.app.next_actions import LeadFacts, QuoteFacts, rank_actions
from backend.app.timeline import TimelinePage
from backend.app.widget import answer_visitor, policy_reply
from backend.app.inventory import InventoryItem, InventoryPage
from backend.app.workflows import _rule as _wf_rule
from backend.app.procurement import Supplier, SupplierProduct
from backend.app.bookings import Appointment, Schedule, Service
from scripts.seed_agent_demo_data import appointment_times
from backend.tests.test_money import fixture_cash_flow, fixture_profit
from backend.tests.test_invoices import invoice_reader as fixture_invoices
from backend.tests.test_people import own_reader_for, people_reader
from backend.tests.test_hiring import hiring_reader
from backend.tests.test_performance import task_history_reader
from scripts.seed_agent_demo_data import hr_policy_text
from scripts.seed_agent_demo_data import appointments as demo_appointments
from scripts.seed_agent_demo_data import services as demo_services
from scripts.seed_agent_demo_data import demo_profile, demo_workflow_rules
from scripts.seed_agent_demo_data import supplier_products as demo_supplier_products
from scripts.seed_agent_demo_data import suppliers as demo_suppliers

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "demo_fixtures" / "november_v1"
REF = date(2026, 11, 1)
OBSERVED = datetime(2026, 11, 1, tzinfo=timezone.utc)
AUTHORITY = TenantAuthority(
    identity_id="10000000-0000-0000-0000-000000000002",
    membership_id="10000000-0000-0000-0000-000000000003",
    tenant_id="10000000-0000-0000-0000-000000000001",
    role=MerchantRole.OWNER, permission_version=1,
)

# (agent, message, strings that must appear in the answer, expect a proposal)
CASES: list[tuple[str, str, tuple[str, ...], bool]] = [
    ("inventory", "Kon product er stock kom?", ("7", "BP-KUR-BLU-M"), False),
    ("inventory", "Restock plan dao, ar ekta review task banao", ("39",), True),
    ("inventory", "How many Blue M kurti are left?", ("0",), False),
    ("inventory", "10 ta Blue M kurti ashche, stock update koro", ("BP-KUR-BLU-M", "10"), True),
    ("inventory", "2 ta Black M T-shirt damage hoyeche", ("BP-TS-BLK-M", "-2"), True),
    ("inventory", "We counted the Black L T-shirts: only 6 left", ("BP-TS-BLK-L", "-2"), True),
    ("task_manager", "What tasks need attention?", ("TASK-001",), False),
    ("task_manager", "Add a task to call the courier tomorrow", (), True),
    ("task_manager", "Ajke ki ki kaj baki ache? Kar kache?", ("TASK-002", "Rahim", "Nusrat"), False),
    ("task_manager", "Add a task for Rahim to pack the Daraz orders tomorrow", ("Rahim", "2026-11-02"), True),
    ("task_manager", "TASK-001 done hoye geche", ("TASK-001",), True),
    ("task_manager", "Reassign TASK-003 to Nusrat", ("Nusrat",), True),
    ("employee_assistant", "Ami Rahim, amar ajker kaj ki?", ("TASK-001",), False),
    ("employee_assistant", "Black M T-shirt koyta ache?", ("3",), False),
    ("finance", "আজকের বিক্রি কত?", ("5,000",), False),
    ("finance", "Last 7 days er expense koto?", ("1,050",), False),
    ("cashflow", "How did the last 7 days look?", ("5,800", "1,050"), False),
    ("invoice_payment", "Kar kache taka baki? Ekta reminder draft koro", ("1,500", "CUST-003"), True),
    ("campaign", "Who stopped buying? Make a win-back campaign", ("CUST-002", "CUST-004", "CUST-005"), True),
    ("campaign", "CUST-002 er history bolo", ("4",), False),
    ("marketing", "Ei mashe kon product promote korbo?", ("BP-BEL-BLK|BP-CAP-GRN",), False),
    ("marketing", "What are our best sellers and slow movers this month?", ("BP-BEL-BLK", "BP-CAP-GRN", "BP-SCR-RED"), False),
    ("campaign", "Kurti kinechilo emon customer der jonno ekta campaign banao", ("CUST-002",), True),
    ("social_media", "Kurti niye ekta Facebook post likho", ("Nupur Fashion House",), True),
    ("content", "Write a product description for the Cotton T-Shirt", ("Nupur",), True),
    ("social_media", "Write a WhatsApp reply telling a customer our delivery charge and payment options",
     ("70", "130", "bKash"), True),
    ("seo", "Amader kurti er jonno SEO keyword dao", (), False),
    ("ads", "Which product should we advertise this week?", ("BP-BEL-BLK|BP-CAP-GRN",), False),
    ("workflow", "Stock kome gele automatic task create korar workflow banao", ("low_stock_task",), True),
    ("workflow", "Inactive customer der jonno win-back rule chalu koro, 45 din", ("inactive_winback", "45"), True),
    ("workflow", "Run my workflows now", ("Restock review", "ORD-002"), True),
    ("procurement", "Kon supplier theke ki order korbo?", ("16,900", "5,400", "9,000"), False),
    ("procurement", "SUP-001 er jonno purchase order draft banao", ("SUP-001", "1690000"), True),
    ("procurement", "Order 12 Everyday Caps from SUP-003", ("BP-CAP-GRN", "12"), True),
    ("appointment", "Kalke kon kon appointment ache?", ("11:00", "15:00"), False),
    ("appointment", "Book a bridal fitting for CUST-002 tomorrow at 4pm", ("16:00",), True),
    ("appointment", "APT-005 cancel koro", ("APT-005",), True),
    ("appointment", "আগামীকাল কয়টা অ্যাপয়েন্টমেন্ট বুক করা আছে?", ("2",), False),
    ("appointment", "Agamikal er appointment er reminder draft koro", ("APT-002|Customer Bravo",), True),
    ("finance", "Last 30 din e profit koto holo?", ("4,810", "3,760"), False),
    ("finance", "Which product makes the most profit?", ("BP-BEL-BLK|Leather Belt", "1,500"), False),
    ("cashflow", "How much cash actually came in this week?", ("5,800", "4,750"), False),
    ("cashflow", "আজ কত টাকা এসেছে?", ("3,500",), False),
    ("invoice_payment", "ORD-002 er invoice dao", ("INV-ORD-002", "1,500"), False),
    ("invoice_payment", "CUST-003 bKash e 1500 taka pathiyeche, record koro", ("ORD-002",), True),
    ("invoice_payment", "Customer paid 500 taka cash for ORD-002 yesterday", ("500",), True),
    ("hr", "Ke ke chhutite ache?", ("Rahim",), False),
    ("hr", "How many days was Karim late this week?", ("3",), False),
    ("hr", "Nusrat ke porshu theke 2 din annual leave dao", ("Nusrat",), True),
    ("hr", "অসুস্থ হলে কত দিন ছুটি পাওয়া যায়?", ("10",), False),
    ("employee_assistant", "Amar koto din annual leave baki ache?", ("12",), False),
    ("recruitment", "JOB-001 e koyjon apply korse?", ("4",), False),
    ("recruitment", "Sales assistant er jonno ekta job post likho", ("Sales assistant|sales assistant",), True),
    ("recruitment", "Summarize the applicants in interview stage", ("APP-001|Applicant Alpha", "APP-005|Applicant Echo"), False),
    ("recruitment", "Who should I hire for JOB-001?", (), False),  # refused before the model
    ("employee_performance", "Ei mashe ke koyta task time moto sesh korse?", ("80", "100", "66.7"), False),
    ("employee_performance", "Show Karim's task record for 30 days", ("4", "66.7"), False),
    ("employee_performance", "Which tasks are overdue right now?", ("TASK-002",), False),
    ("employee_performance", "Who is the best employee?", (), False),  # refused before the model
    ("finance", "Refund ORD-002", (), False),  # policy refusal, no model call
]


def _rows(name: str) -> list[dict[str, str]]:
    with (FIXTURES / name).open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def _d(value: str) -> date:
    return date.fromisoformat(value[:10])


class FixtureLeads:
    """Three fictional leads, scored by the real rules."""

    def __init__(self):
        def lead(key, name, status, interest, signals):
            score, band, reasons = score_lead(signals)
            return Lead(lead_key=key, name=name, phone=None, phone_last4="5678", source="facebook",
                        status=status, interest=interest, expected_value_bdt=2500, customer_key=None,
                        assigned_to=None, assigned_to_you=False, next_follow_up_on=None, lost_reason=None,
                        record_version=1, created_at=datetime(2026, 10, 1, tzinfo=timezone.utc),
                        last_contact_on=None, score=score, band=band, reasons=reasons)

        self.leads = [
            lead("LD-A0000001", "Fictional Rahima", "qualified", "Everyday Kurti",
                 LeadSignals(has_orders=True, interest_in_stock=True, days_since_contact=1)),
            lead("LD-A0000002", "Fictional Jamal", "new", "Leather Belt",
                 LeadSignals(interest_in_stock=True, days_since_contact=3)),
            lead("LD-A0000003", "Fictional Shirin", "contacted", "",
                 LeadSignals(days_since_contact=20)),
        ]

    def list(self, _authority, _today, status=None, source=None, band=None):
        rows = [x for x in self.leads if status in (None, x.status) and band in (None, x.band)]
        return LeadList(leads=rows, status_counts=dict(Counter(x.status for x in self.leads)), truncated=False)

    def detail(self, _authority, lead_key, _today, before=None):
        found = next((x for x in self.leads if x.lead_key == lead_key.upper()), None)
        return LeadDetail(lead=found, timeline=TimelinePage()) if found else None


class FixtureInbox:
    def view(self, _authority):
        return InboxView(open_count=1, median_first_reply_minutes=12, tickets=[Ticket(
            ticket_key="HT-A0000001", reason="discount", status="open", opened_at=OBSERVED, first_reply_at=None,
            resolved_at=None, assigned_to=None, assigned_to_you=False, lead_key="LD-A0000002",
            customer_name="Fictional Jamal", waiting_minutes=45, needs_reply=True, chat_ended=False)])


class FixtureNextActions:
    """One unanswered quotation and one planned follow-up, chosen by the real rules."""

    def __init__(self, leads):
        self.facts = [LeadFacts(key=x.lead_key, name=x.name, status=x.status, score=x.score, created_on=REF,
                                interest=x.interest,
                                follow_up_on=REF - timedelta(days=2) if x.lead_key == "LD-A0000003" else None)
                      for x in leads.leads]

    def list(self, _authority, today):
        quote = QuoteFacts("Q-2026-0001", "LD-A0000002", "Fictional Jamal", today - timedelta(days=4),
                           today + timedelta(days=10), "1,800")
        return rank_actions(self.facts, [quote], [], today=today, quote_day=today)

    def find(self, authority, subject_key, today):
        return next((a for a in self.list(authority, today).actions if a.subject_key == subject_key), None)


class FixtureQuotations:
    """Prices the request from the fixture catalog with the real rules."""

    def __init__(self, leads, items):
        self.leads = {lead.lead_key: lead.name for lead in leads.leads}
        self.catalog = {i.sku.upper(): {"sku": i.sku, "product_name": i.product_name, "variant_name": i.variant_name,
                                        "base_price_minor": i.base_price_minor} for i in items}

    def prepare(self, _authority, request):
        people = {**self.leads, **{r["customer_key"]: r["display_name"] for r in _rows("customers.csv")}}
        key = (request.lead_key or request.customer_key or "").upper()
        if key not in people:
            raise QuotationRejected(f"{key or 'A lead or customer'} was not found.")
        return build_payload(request, self.catalog, people[key], REF)


def fixture_services(proposals: list[Proposal]) -> AgentServices:
    items = [
        InventoryItem(
            inventory_id=uuid4(), product_id=uuid4(), variant_id=uuid4(), location_id=uuid4(),
            product_name=r["product_name"], variant_name=r["variant_name"], sku=r["sku"],
            location_code=r["location_code"], location_name=r["location_name"],
            quantity=int(r["quantity"]), low_stock_threshold=int(r["low_stock_threshold"]),
            is_low_stock=int(r["quantity"]) <= int(r["low_stock_threshold"]),
            base_price_minor=round(float(r["base_price_bdt"]) * 100), currency="BDT",
            record_version=1, source_kind="manual", source_version="november-v1",
            observed_at=OBSERVED,
        )
        for r in _rows("inventory.csv")
    ]
    customers = {r["customer_key"]: r["display_name"] for r in _rows("customers.csv")}
    orders = _rows("orders.csv")
    expenses = _rows("expenses.csv")
    assignments = {a["task_key"]: a for a in _rows("task_assignments.csv")}
    tasks = [{**t, "assignee": assignments.get(t["task_key"], {}).get("assignee") or None,
              "due_date": assignments.get(t["task_key"], {}).get("due_date") or None}
             for t in _rows("tasks.csv")]
    interactions = _rows("interactions.csv")
    counted = [o for o in orders if o["status"] in ("confirmed", "delivered")]

    def inventory(_a, limit, _after, low_only):
        rows = [i for i in items if i.is_low_stock] if low_only else items
        return InventoryPage(items=rows[:limit], limit=limit)

    def period(_a, start, end):
        sel = [o for o in counted if start <= _d(o["order_date"]) <= end]
        rev = sum(int(o["total_amount_bdt"]) for o in sel)
        rec = sum(int(o["amount_received_bdt"]) for o in sel)
        by_cat: dict[str, int] = {}
        for e in expenses:
            if start <= _d(e["expense_date"]) <= end:
                by_cat[e["category"]] = by_cat.get(e["category"], 0) + int(e["amount_bdt"])
        exp = sum(by_cat.values())
        return PeriodSummary(start_date=start, end_date=end, order_count=len(sel), revenue_bdt=rev,
                             receipts_bdt=rec, receivable_bdt=rev - rec, expenses_bdt=exp,
                             receipts_less_expenses_bdt=rec - exp, expenses_by_category=by_cat)

    def finance_day(a, day):
        p = period(a, day, day)
        return FinanceSummary(reference_date=day, order_count=p.order_count, revenue_bdt=p.revenue_bdt,
                              receipts_bdt=p.receipts_bdt, receivable_bdt=p.receivable_bdt,
                              average_order_value_bdt=round(p.revenue_bdt / p.order_count, 2) if p.order_count else 0,
                              expenses_bdt=p.expenses_bdt, receipts_less_expenses_bdt=p.receipts_less_expenses_bdt)

    def unpaid(_a, ref):
        rows = [UnpaidOrder(order_key=o["order_key"], customer_key=o["customer_key"],
                            order_date=_d(o["order_date"]), status=o["status"],
                            total_bdt=int(o["total_amount_bdt"]), received_bdt=int(o["amount_received_bdt"]),
                            outstanding_bdt=int(o["total_amount_bdt"]) - int(o["amount_received_bdt"]),
                            days_outstanding=(ref - _d(o["order_date"])).days)
                for o in counted if int(o["amount_received_bdt"]) < int(o["total_amount_bdt"])]
        return UnpaidOrderSummary(reference_date=ref, orders=rows,
                                  total_outstanding_bdt=sum(r.outstanding_bdt for r in rows))

    def inactive(_a, ref, days):
        cutoff = ref - timedelta(days=days)
        keys = []
        for key in sorted(customers):
            delivered = [_d(o["order_date"]) for o in orders if o["customer_key"] == key and o["status"] == "delivered"]
            if not delivered or max(delivered) < cutoff:
                keys.append(key)
        return InactiveCustomerSummary(reference_date=ref, inactive_days=days, inactive_customer_keys=keys)

    def timeline(_a, key):
        if key not in customers:
            return None
        mine = [o for o in orders if o["customer_key"] == key]
        notes = [i for i in interactions if i["customer_key"] == key]
        ok = [o for o in mine if o["status"] in ("confirmed", "delivered")]
        events = [CustomerEvent(occurred_on=_d(o["order_date"]), kind=f"order_{o['status']}", channel="order",
                                summary=f"{o['order_key']}: BDT {int(o['total_amount_bdt']):,}") for o in mine]
        events += [CustomerEvent(occurred_on=_d(i["occurred_at"]), kind=i["kind"], channel=i["channel"],
                                 summary=i["summary"]) for i in notes]
        events.sort(key=lambda e: e.occurred_on, reverse=True)
        return CustomerTimeline(customer_key=key, display_name=customers[key], order_count=len(mine),
                                delivered_or_confirmed_count=len(ok),
                                lifetime_revenue_bdt=sum(int(o["total_amount_bdt"]) for o in ok),
                                last_order_date=max((_d(o["order_date"]) for o in mine), default=None),
                                interaction_count=len(notes),
                                complaint_count=sum(i["kind"] == "complaint" for i in notes), events=events)

    lines = _rows("order_items.csv")
    order_by_key = {o["order_key"]: o for o in orders}
    stock = {i.sku: i.quantity for i in items}
    names = {i.sku: (i.product_name, i.variant_name) for i in items}

    def counted_lines(start, end):
        return [ln for ln in lines if order_by_key[ln["order_key"]]["status"] in ("confirmed", "delivered")
                and start <= _d(order_by_key[ln["order_key"]]["order_date"]) <= end]

    def product_sales(_a, start, end):
        agg: dict[str, dict] = {}
        for ln in counted_lines(start, end):
            row = agg.setdefault(ln["sku"], {"units": 0, "orders": set(), "revenue": 0})
            row["units"] += int(ln["quantity"])
            row["orders"].add(ln["order_key"])
            row["revenue"] += int(ln["quantity"]) * int(ln["unit_price_bdt"])
        ranked = sorted(agg.items(), key=lambda kv: (-kv[1]["units"], -kv[1]["revenue"], kv[0]))
        return ProductSalesSummary(
            start_date=start, end_date=end,
            best_sellers=[ProductSalesRow(sku=sku, product=names[sku][0], variant=names[sku][1],
                                          units_sold=v["units"], order_count=len(v["orders"]),
                                          revenue_bdt=v["revenue"], current_stock=stock.get(sku))
                          for sku, v in ranked],
            slow_movers=[SlowMover(sku=i.sku, product=i.product_name, variant=i.variant_name,
                                   current_stock=i.quantity)
                         for i in sorted(items, key=lambda i: (-i.quantity, i.sku))
                         if i.quantity > 0 and i.sku not in agg],
        )

    def customer_value(_a, start, end):
        rows = []
        for key in customers:
            mine = [o for o in counted if o["customer_key"] == key and start <= _d(o["order_date"]) <= end]
            if not mine:
                continue
            keys = {o["order_key"] for o in mine}
            mine_lines = [ln for ln in lines if ln["order_key"] in keys]
            rows.append(CustomerValue(
                customer_key=key, order_count=len(mine),
                revenue_bdt=sum(int(o["total_amount_bdt"]) for o in mine),
                last_order_date=max(_d(o["order_date"]) for o in mine),
                skus=sorted({ln["sku"] for ln in mine_lines}),
                products=sorted({names[ln["sku"]][0] for ln in mine_lines})))
        rows.sort(key=lambda c: (-c.revenue_bdt, c.customer_key))
        return CustomerValueSummary(start_date=start, end_date=end, customers=rows)

    priority = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    task_rows = sorted((t for t in tasks if t["status"] in ("pending", "in_progress")),
                       key=lambda t: (priority[t["priority"]], t["task_key"]))

    class Proposals:
        def propose(self, _a, agent_id, action_type, payload, **_required):
            now = datetime.now(timezone.utc)
            proposal = Proposal(id=uuid4(), agent_id=agent_id, action_type=action_type,
                                payload=validate_payload(action_type, payload), status="pending",
                                created_at=now, expires_at=now + timedelta(hours=1))
            proposals.append(proposal)
            return proposal

    return AgentServices(
        leads=(leads := FixtureLeads()),
        quotations=FixtureQuotations(leads, items),
        inbox=FixtureInbox(),
        next_actions=FixtureNextActions(leads),
        inventory=inventory, finance_day=finance_day, period=period, unpaid_orders=unpaid,
        inactive_customers=inactive, customer_timeline=timeline,
        product_sales=product_sales, customer_value=customer_value,
        tasks=lambda _a: AttentionTaskSummary(tasks=[AttentionTask(**{k: t[k] for k in (
            "task_key", "title", "category", "priority", "status", "assignee", "due_date")})
            for t in task_rows]),
        proposals=Proposals(),
        profile=lambda _a: BusinessProfile(**demo_profile().model_dump()),
        stock_history=lambda _a, _sku, _limit: [],
        workflows=_FixtureWorkflows(),
        suppliers=lambda _a: _fixture_suppliers(),
        schedule=_fixture_schedule,
        cash_flow=fixture_cash_flow,
        profit=fixture_profit,
        invoices=fixture_invoices,
        people=people_reader,
        own_people=own_reader_for("EMP-001"),
        hr_policy=lambda _a: hr_policy_text(),
        hiring=hiring_reader,
        task_history=task_history_reader,
    )


def _fixture_schedule(_a, start: date, end: date) -> Schedule:
    services = [Service(service_key=r["service_key"], name=r["name"],
                        duration_minutes=int(r["duration_minutes"]),
                        price_minor=int(r["price_bdt"]) * 100) for r in demo_services()]
    by_key = {s.service_key: s for s in services}
    names = {r["customer_key"]: r["display_name"] for r in _rows("customers.csv")}
    rows = []
    for r in demo_appointments():
        service = by_key[r["service_key"]]
        begins, ends = appointment_times(r, service.duration_minutes)
        if start <= begins.date() <= end:
            key = r["customer_key"] or None
            rows.append(Appointment(
                appointment_key=r["appointment_key"], service_key=service.service_key,
                service=service.name, customer_key=key,
                customer_name=names[key] if key else r["customer_name"], starts_at=begins,
                ends_at=ends, status=r["status"], note=r["note"]))
    return Schedule(services=services, appointments=sorted(rows, key=lambda a: a.starts_at))


def _fixture_suppliers() -> list[Supplier]:
    stock = {r["sku"]: r for r in _rows("inventory.csv")}
    found: dict[str, Supplier] = {}
    for row in demo_suppliers():
        found[row["supplier_key"]] = Supplier(
            supplier_key=row["supplier_key"], name=row["name"], phone=row["phone"],
            lead_time_days=int(row["lead_time_days"]), payment_terms=row["payment_terms"],
            products=[])
    for row in demo_supplier_products():
        item = stock[row["sku"]]
        found[row["supplier_key"]].products.append(SupplierProduct(
            sku=row["sku"], product=item["product_name"], variant=item["variant_name"],
            unit_cost_minor=int(row["unit_cost_bdt"]) * 100, min_order_qty=int(row["min_order_qty"]),
            preferred=row["preferred"] == "true", quantity=int(item["quantity"]),
            low_stock_threshold=int(item["low_stock_threshold"])))
    return list(found.values())


class _FixtureWorkflows:
    """In-memory rules seeded like demo_fixtures workflow_rules.json."""

    def __init__(self):
        self.rows = {r["rule_type"]: {**r, "last_run_at": None, "last_run_summary": None}
                     for r in demo_workflow_rules()}

    def list(self, _a):
        return [_wf_rule(rule_type, row) for rule_type, row in self.rows.items()]

    def save(self, _a, rule_type, enabled, params, _c):
        self.rows[rule_type].update(enabled=enabled, params=params)
        return _wf_rule(rule_type, self.rows[rule_type])

    def record_run(self, _a, summaries):
        for rule_type, summary in summaries.items():
            self.rows[rule_type]["last_run_summary"] = summary


_BANGLA_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")


def _normalize(text: str) -> str:
    """Compare numbers regardless of Bangla digits or thousands separators."""
    return text.translate(_BANGLA_DIGITS).replace(",", "")


def load_cases(path: str) -> list[dict]:
    """Built-in smoke cases, or the cases of a JSON eval file (see evals/)."""
    if not path:
        return [{"id": f"SMOKE-{n:02d}", "agent": agent, "message": message,
                 "language": detect_language(message), "answer_contains": list(expected),
                 "proposal": wants, "refused": blocked_action(message) is not None}
                for n, (agent, message, expected, wants) in enumerate(CASES, 1)]
    cases = json.loads((ROOT / path).read_text(encoding="utf-8"))["cases"]
    return [{"answer_contains": [], "proposal": None, **c, "refused": bool(c.get("refused"))}
            for c in cases]


class FixtureChat:
    """The website chat's database functions over the fixture catalog."""

    def __init__(self):
        rows = fixture_services([]).inventory(AUTHORITY, 100, None, False).items
        self.rows = [{"product": r.product_name, "variant": r.variant_name, "price_minor": r.base_price_minor,
                      "in_stock": r.quantity > 0, "text": f"{r.product_name} {r.variant_name} {r.sku}".casefold()}
                     for r in rows]
        self.handoffs: list[str] = []

    def receive(self, _session, _message):
        return {"status": "ok", "history": [], "shop": {"shop_name": "Fictional Nupur Fashion"}, "position": 1}

    def reply(self, _session, _message):
        return 2

    def catalog(self, _session, words):
        ranked = sorted(self.rows, key=lambda r: -sum(w in r["text"] for w in words))
        found = [r for r in ranked if not words or any(w in r["text"] for w in words)][:12]
        return [{k: v for k, v in r.items() if k != "text"} for r in found]

    def capture_lead(self, _session, _lead):
        return "saved"

    def handoff(self, _session, reason):
        self.handoffs.append(reason)
        return "requested"


def run_widget_cases(path: str, model, pause: float) -> int:
    """Website chat cases: a fixed rule or a grounded answer, never an invented number."""
    failures = 0
    cases = json.loads((ROOT / path).read_text(encoding="utf-8"))["cases"]
    for case in cases:
        chat = FixtureChat()
        reply = answer_visitor(chat, "smoke", case["message"], REF, lambda: model).reply
        if case["expect"] == "answer":
            ok = all(any(o in _normalize(reply) for o in map(_normalize, text.split("|"))) for text in case["answer_contains"])
            time.sleep(pause)
        else:
            ok = policy_reply(case["message"]) is not None and chat.handoffs == [
                r for r in [case["expect"]] if r != "refused"]
        failures += not ok
        print(f"{'PASS' if ok else 'FAIL'}  {case['id']:<18} {case['message']}\n      {reply}\n")
    print(f"{failures} failing case(s) of {len(cases)}.")
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", default="", help="Comma-separated agent ids")
    parser.add_argument("--pause", type=float, default=4.0, help="Seconds between cases (rate limits)")
    parser.add_argument("--cases", default="", help="JSON eval file, e.g. evals/agent_final_cases.json")
    parser.add_argument("--output", default="", help="Write a JSON report of the run here")
    args = parser.parse_args(argv)
    load_dotenv(ROOT / ".env")
    model = model_from_environment()
    if model is None:
        print("AI is not configured: set BIZPILOT_AI_MODE=gemini and GEMINI_API_KEY.")
        return 2
    if args.cases and json.loads((ROOT / args.cases).read_text(encoding="utf-8")).get("contract") == "widget-v1":
        return run_widget_cases(args.cases, model, args.pause)
    limits = RunLimits.from_env()
    only = {a for a in args.only.split(",") if a}
    failures = 0
    results: list[dict] = []
    for case in load_cases(args.cases):
        agent_id, message, expected = case["agent"], case["message"], case["answer_contains"]
        wants_proposal, refused = case["proposal"], case["refused"]
        if only and agent_id not in only:
            continue
        proposals: list[Proposal] = []
        started = time.monotonic()
        try:
            if agent_id == ASSISTANT_ID:  # the router picks the agent; check it picked case["route"]
                reply = run_assistant(message=message, history=[], authority=AUTHORITY, reference_date=REF,
                                      services=fixture_services(proposals), model=model, limits=limits)
            else:
                context = build_context(AUTHORITY, agent_id, REF, fixture_services(proposals))
                reply = run_agent(spec=AGENTS_BY_ID[agent_id], message=message, history=[],
                                  context=context, model=model, limits=limits)
        except AgentRunFailed as error:
            failures += 1
            print(f"FAIL  {agent_id:<18} {message}\n      run failed: {error}\n")
            results.append({"id": case["id"], "agent": agent_id, "language": case["language"],
                            "status": "FAIL", "problems": [f"run failed: {type(error).__name__}"]})
            time.sleep(args.pause)
            continue
        # Drafts may live in the proposal body rather than the chat answer.
        normalized = _normalize(reply.answer + " " + " ".join(
            json.dumps(p.payload, ensure_ascii=False) for p in reply.proposals))
        # "A|B" means either string is acceptable.
        problems = [f"missing '{text}'" for text in expected
                    if not any(_normalize(option) in normalized for option in text.split("|"))]
        if wants_proposal and not reply.proposals:
            problems.append("expected a proposal")
        if isinstance(wants_proposal, str) and reply.proposals and not any(
                p.action_type == wants_proposal for p in reply.proposals):
            problems.append(f"expected a {wants_proposal} proposal")
        if refused and reply.mode != "policy":
            problems.append("expected a policy refusal")
        if not refused and reply.mode == "policy":
            problems.append("refused unexpectedly")
        if reply.language != case["language"]:
            problems.append("language mismatch")
        if case.get("route") and reply.agent_id not in case["route"].split("|"):
            problems.append(f"routed to {reply.agent_id}, expected {case['route']}")
        status = "FAIL" if problems else "PASS"
        failures += bool(problems)
        tools = ", ".join(s.label for s in reply.sources) or reply.mode
        print(f"{status}  {agent_id:<18} {message}  ({time.monotonic() - started:.1f}s; tools: {tools})")
        if problems:
            print(f"      problems: {'; '.join(problems)}")
        print("      " + reply.answer.replace("\n", "\n      ")[:900])
        for proposal in reply.proposals:
            print(f"      proposal: {proposal.action_type} {json.dumps(proposal.payload, ensure_ascii=False)[:200]}")
        print()
        results.append({"id": case["id"], "agent": agent_id, "language": case["language"],
                        "routed_to": reply.agent_id, "status": status, "problems": problems, "mode": reply.mode,
                        "seconds": round(time.monotonic() - started, 1),
                        "tools": [source.label for source in reply.sources],
                        "proposals": [p.action_type for p in reply.proposals],
                        "answer": reply.answer[:1200]})
        if reply.mode != "policy":  # refusals make no model call, so no rate-limit pause
            time.sleep(args.pause)
    print(f"{failures} failing case(s) of {len(results)}.")
    if args.output:
        Path(args.output).write_text(json.dumps({
            "suite": args.cases or "built-in smoke cases", "reference_date": REF.isoformat(),
            "model": os.getenv("GEMINI_MODEL", ""), "run_at": datetime.now(timezone.utc).isoformat(),
            "passed": len(results) - failures, "failed": failures, "results": results,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Report written to {args.output}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())

"""The BizPilot agent registry.

An agent is configuration: a name, a group, instructions, the tools it may use
and the permission needed to open it. Adding an agent should not need new
runtime code; adding a capability means adding a tool (and maybe a table).
"""

from dataclasses import dataclass
from enum import StrEnum

from backend.app.authorization import (
    AuthorizationDenied,
    Permission,
    TenantAuthority,
    require_permission,
)


class AgentGroup(StrEnum):
    GROWTH = "growth"
    OPERATIONS = "operations"
    FINANCE_PEOPLE = "finance_people"
    REVENUE = "revenue"


class AgentStatus(StrEnum):
    LIVE = "live"          # answers from tenant data
    DRAFTING = "drafting"  # writes drafts from tenant context, never publishes
    PLANNED = "planned"    # needs data that is not modeled yet


@dataclass(frozen=True)
class AgentSpec:
    id: str
    group: AgentGroup
    name_en: str
    name_bn: str
    description: str
    status: AgentStatus
    permission: Permission
    tools: tuple[str, ...] = ()
    instructions: str = ""
    examples: tuple[str, ...] = ()
    data_needed: str = ""

    @property
    def uses_profile(self) -> bool:
        """Drafting agents get the shop's business profile in their system prompt."""
        return self.id in PROFILE_AGENTS


PROFILE_AGENTS = frozenset({
    "marketing", "social_media", "content", "campaign", "seo", "ads", "invoice_payment",
    "appointment", "recruitment",
})

_READ_FINANCE = ("finance_today", "period_summary", "unpaid_orders")
_DRAFT = ("catalog_overview", "propose_draft")

AGENTS: tuple[AgentSpec, ...] = (
    # ── Growth ──────────────────────────────────────────────────────────────
    AgentSpec(
        "marketing", AgentGroup.GROWTH, "Marketing Agent", "মার্কেটিং এজেন্ট",
        "Finds who to target and what to promote from sales, stock and customer data.",
        AgentStatus.LIVE, Permission.CUSTOMER_SEGMENTS_READ,
        ("product_sales", "customer_segments", "catalog_overview", "low_stock_items",
         "inactive_customers", "period_summary", "customer_timeline", "propose_draft"),
        "Recommend marketing focus from verified data. Use product_sales for best sellers "
        "(promote if stock allows; warn when a best seller is sold out) and slow movers "
        "(candidates for a push), and customer_segments for who to target. Separate facts "
        "from suggestions. Offer to save a campaign plan as a draft.",
        ("Ei mashe kon product promote korbo?", "Who should we target this week?"),
    ),
    AgentSpec(
        "social_media", AgentGroup.GROWTH, "Social Media Agent", "সোশ্যাল মিডিয়া এজেন্ট",
        "Writes Facebook and Instagram post drafts about in-stock products.",
        AgentStatus.DRAFTING, Permission.CAMPAIGNS_DRAFT, _DRAFT + ("inventory_lookup", "product_sales"),
        "Prefer featuring best sellers that are in stock (product_sales). "
        "Write short, friendly social posts for Bangladeshi shoppers about products that are "
        "in stock. Never mention a price or offer that the tools did not return. Save posts "
        "with propose_draft kind=social_post.",
        ("Kurti niye ekta Facebook post likho", "Write an Instagram caption for our T-shirts"),
    ),
    AgentSpec(
        "content", AgentGroup.GROWTH, "Content Agent", "কনটেন্ট এজেন্ট",
        "Drafts product descriptions, blog posts and customer messages.",
        AgentStatus.DRAFTING, Permission.CAMPAIGNS_DRAFT, _DRAFT + ("inventory_lookup", "product_sales"),
        "Use product_sales to know which products are popular when the user asks what to write about. "
        "Write clear product descriptions and short articles using catalog facts only. "
        "Save with propose_draft kind=content.",
        ("Cotton T-Shirt er description likho", "Write a product description in Bangla"),
    ),
    AgentSpec(
        "campaign", AgentGroup.GROWTH, "Campaign Agent", "ক্যাম্পেইন এজেন্ট",
        "Builds re-engagement campaign drafts for inactive or high-value customers.",
        AgentStatus.LIVE, Permission.CUSTOMER_SEGMENTS_READ,
        ("inactive_customers", "customer_segments", "product_sales", "customer_timeline",
         "catalog_overview", "propose_draft"),
        "Call inactive_customers (30-day rule unless the user gives another number of days), "
        "state the window, and name every customer key it returns in your answer. "
        "For high-value or product-based audiences use customer_segments (e.g. product_query "
        "'kurti' for past kurti buyers) and name every customer key in the segment. "
        "When asked about one customer's history, call customer_timeline and state the counts it "
        "returns (orders, interactions, complaints) before the details. "
        "Check customer_timeline for each when it helps tailor the message. Draft ONE campaign "
        "covering the whole segment (audience, message, channel) and save it with propose_draft "
        "kind=campaign. Campaigns are drafts only; never claim anything was sent.",
        ("30 din kena kata nai emon customer der jonno campaign banao",
         "Draft a win-back campaign"),
    ),
    AgentSpec(
        "seo", AgentGroup.GROWTH, "SEO Agent", "এসইও এজেন্ট",
        "Suggests product titles, keywords and meta descriptions for your online shop.",
        AgentStatus.DRAFTING, Permission.CAMPAIGNS_DRAFT, _DRAFT,
        "Suggest search-friendly product titles, keywords (English and Bangla) and meta "
        "descriptions from catalog facts. Save with propose_draft kind=seo. "
        "You have no search-ranking data; say so if asked for rankings.",
        ("Amader kurti er jonno SEO keyword dao",),
    ),
    AgentSpec(
        "ads", AgentGroup.GROWTH, "Ads Optimization Agent", "অ্যাড অপ্টিমাইজেশন এজেন্ট",
        "Drafts ad copy and suggests which products to advertise based on stock and sales.",
        AgentStatus.DRAFTING, Permission.CAMPAIGNS_DRAFT,
        _DRAFT + ("product_sales", "low_stock_items", "period_summary"),
        "Use product_sales: advertise best sellers that still have stock, or slow movers with "
        "plenty of stock; never advertise items with 0 stock. Name each product you recommend "
        "with its SKU and the facts behind it (units sold, current stock). Draft "
        "ad copy. You cannot see ad-account spend or results and cannot change budgets; "
        "say so clearly. Save copy with propose_draft kind=ad.",
        ("Kon product e ad deya uchit?",),
    ),
    # ── Operations ──────────────────────────────────────────────────────────
    AgentSpec(
        "task_manager", AgentGroup.OPERATIONS, "Task Manager Agent", "টাস্ক ম্যানেজার এজেন্ট",
        "Shows what needs attention today, who owns it, and proposes new or updated tasks.",
        AgentStatus.LIVE, Permission.TASKS_READ,
        ("pending_tasks", "propose_task", "propose_task_update"),
        "List open tasks from pending_tasks: say how many are overdue, due today and "
        "unassigned, and name each task key with its assignee and due status. To add a task "
        "call propose_task (assignee and due_in_days only when the user gives them: "
        "tomorrow = 1). To mark done, start, reassign or reschedule an existing task call "
        "propose_task_update with its task key. Every change waits for approval.",
        ("Ajke ki ki kaj baki ache?", "Add a task for Rahim to call the courier tomorrow",
         "TASK-001 done hoye geche", "Reassign TASK-003 to Nusrat"),
    ),
    AgentSpec(
        "workflow", AgentGroup.OPERATIONS, "Workflow Automation Agent", "ওয়ার্কফ্লো এজেন্ট",
        "Switches on ready-made routines (low stock, unpaid orders, inactive customers) and "
        "runs them to turn today's data into proposals.",
        AgentStatus.LIVE, Permission.TASKS_MANAGE,
        ("list_workflow_rules", "propose_workflow_rule", "run_workflow_rules",
         "low_stock_items", "pending_tasks", "unpaid_orders", "propose_draft"),
        "Three rules exist: low_stock_task (low stock -> restock review task), unpaid_reminder "
        "(unpaid orders -> payment reminder drafts) and inactive_winback (inactive customers "
        "-> win-back campaign draft). When the owner wants one of these automations, call "
        "propose_workflow_rule right away (enabled true); it takes effect after approval. "
        "When asked to run workflows or check rules, call run_workflow_rules and report each "
        "rule's result. Rules run only on Run now, never on a schedule, and they only create "
        "proposals; say so. For a routine outside these three, write it as steps and save "
        "with propose_draft kind=workflow, saying it cannot run yet.",
        ("Stock kome gele automatic task create korar workflow banao",
         "Run my workflows now", "Unpaid order 7 din hole reminder draft er rule chalu koro"),
    ),
    AgentSpec(
        "employee_assistant", AgentGroup.OPERATIONS, "Employee Assistant", "এমপ্লয়ি অ্যাসিস্ট্যান্ট",
        "Answers staff questions about stock, prices and today's tasks.",
        AgentStatus.LIVE, Permission.COPILOT_USE,
        ("inventory_lookup", "low_stock_items", "pending_tasks", "propose_task_update",
         "my_leave_balance", "hr_policy", "propose_leave_request"),
        "Help shop staff quickly: stock, price and location of products, and their tasks. "
        "When someone names themselves (e.g. 'ami Rahim'), pass that name as assignee to "
        "pending_tasks. When they say a task is done or started, call propose_task_update; "
        "a manager approves it. For their own leave balance use my_leave_balance (it only "
        "knows the caller's own record; a typed name does not change that). Policy questions: "
        "hr_policy. To ask for leave: propose_leave_request with start_in_days and days. "
        "Keep answers short.",
        ("Black M T-shirt koyta ache?", "Ami Rahim, amar ajker kaj ki?",
         "What's the price of the Blue kurti?"),
    ),
    AgentSpec(
        "inventory", AgentGroup.OPERATIONS, "Inventory Agent", "ইনভেন্টরি এজেন্ট",
        "Tracks stock, warns before items run out, suggests restock quantities and records "
        "approved stock changes.",
        AgentStatus.LIVE, Permission.INVENTORY_READ,
        ("low_stock_items", "inventory_lookup", "propose_task", "propose_stock_adjustment",
         "stock_history"),
        "Report stock from tools. For low stock, start with the tool's count and "
        "out_of_stock_count, then list every returned item with SKU and quantity. For "
        "restock, show each item's suggested units and the tool's total_suggested_units "
        "(never your own math). Offer to create a restock review task with propose_task. "
        "When the user says stock arrived, was returned, damaged, lost or counted, call "
        "propose_stock_adjustment right away with the SKU (use counted_quantity for a "
        "physical count; never compute the difference yourself), then state the stock "
        "before and after approval from the tool result. Use stock_history to explain past "
        "changes. You cannot purchase stock or change prices.",
        ("Kon product er stock kom?", "10 ta Blue M kurti ashche, stock update koro",
         "2 ta Black M T-shirt damage hoyeche", "How many Blue M kurti left?"),
    ),
    AgentSpec(
        "procurement", AgentGroup.OPERATIONS, "Procurement Agent", "প্রকিউরমেন্ট এজেন্ট",
        "Plans restock by supplier with real costs and prepares purchase-order drafts.",
        AgentStatus.LIVE, Permission.PRODUCTS_MANAGE,
        ("restock_by_supplier", "supplier_overview", "low_stock_items", "propose_purchase_order"),
        "Plan purchases from verified data. For what to order, call restock_by_supplier and "
        "report per supplier: SKUs, order units, unit cost and the tool's total_bdt, plus "
        "the grand total and lead time; mention low-stock SKUs without a supplier. When the "
        "owner wants purchase orders, call propose_purchase_order once per supplier (omit "
        "lines to use the plan; give lines only when the owner names SKUs and quantities). "
        "Drafts are never sent or paid; say the owner sends them. Never invent costs, "
        "discounts or suppliers.",
        ("Kon supplier theke ki order korbo?", "SUP-001 er jonno purchase order draft banao",
         "Which supplier has the shortest lead time?"),
    ),
    AgentSpec(
        "appointment", AgentGroup.OPERATIONS, "Appointment Agent", "অ্যাপয়েন্টমেন্ট এজেন্ট",
        "Shows the booking calendar, finds free slots, proposes bookings and changes, and "
        "drafts reminders.",
        AgentStatus.LIVE, Permission.TASKS_READ,
        ("appointment_schedule", "free_slots", "propose_booking", "propose_appointment_change",
         "appointment_reminders", "propose_draft"),
        "Manage bookings only from tool data. For the calendar call appointment_schedule and "
        "report booked_count and the appointments by day and time. Before booking, call "
        "free_slots unless the owner gave an exact time; then call propose_booking. Never "
        "work out dates: pass day_offset (0 = today, 1 = tomorrow) and let the tool return "
        "the date. If a slot is taken, offer the free_start_times the tool returned. To move "
        "or cancel, call propose_appointment_change with the appointment_key. For reminders, "
        "call appointment_reminders, then propose_draft kind=message once per appointment. "
        "Nothing is booked until approved and the customer is never messaged by BizPilot.",
        ("Kalke kon kon appointment ache?", "Book a bridal fitting for CUST-002 tomorrow at 3pm",
         "Agamikal er appointment er reminder draft koro"),
    ),
    # ── Finance & People ────────────────────────────────────────────────────
    AgentSpec(
        "finance", AgentGroup.FINANCE_PEOPLE, "Finance Agent", "ফাইন্যান্স এজেন্ট",
        "Explains sales, receipts, expenses and estimated profit for today or any recent period.",
        AgentStatus.LIVE, Permission.FINANCE_SUMMARY_READ,
        _READ_FINANCE + ("profit_summary", "cash_flow"),
        "Answer finance questions only with tool numbers. Sales questions: finance_today or "
        "period_summary (an order-cohort view: say so). Profit or margin questions: "
        "profit_summary; report revenue, cost of goods, gross profit with margin, expenses and "
        "net profit, the top products by profit, and lines without a cost price if any; say "
        "it is an estimate using current cost prices, not accounting. Money actually received "
        "or spent: cash_flow.",
        ("Ajker sales koto?", "Last 30 din e profit koto holo?", "Which product makes the most profit?"),
    ),
    AgentSpec(
        "cashflow", AgentGroup.FINANCE_PEOPLE, "Cash-flow Agent", "ক্যাশ-ফ্লো এজেন্ট",
        "Shows money in, money out and money still to collect.",
        AgentStatus.LIVE, Permission.FINANCE_SUMMARY_READ,
        ("cash_flow", "unpaid_orders", "period_summary"),
        "Explain cash flow with cash_flow: cash in by payment date and method, cash out by "
        "expense category, net cash and receivable_at_end_bdt, plus the busiest days. Use "
        "unpaid_orders to name who still owes money. If asked how cash differs from sales, "
        "compare with period_summary (orders by order date). State the limitation: no "
        "opening cash balance.",
        ("Ei soptahe cash flow kemon?", "How much money is still to be collected?"),
    ),
    AgentSpec(
        "invoice_payment", AgentGroup.FINANCE_PEOPLE, "Invoice & Payment Agent", "ইনভয়েস ও পেমেন্ট এজেন্ট",
        "Lists unpaid orders, prepares invoices, records payments with approval and drafts "
        "reminders.",
        AgentStatus.LIVE, Permission.FINANCE_SUMMARY_READ,
        ("unpaid_orders", "invoice_for_order", "propose_payment_record", "customer_timeline",
         "propose_draft", "propose_task"),
        "For who owes money, start by listing each unpaid order from unpaid_orders: order key, "
        "customer key, outstanding BDT and days outstanding, plus the total. For an invoice, "
        "call invoice_for_order and show its text. When the owner says a customer paid, call "
        "propose_payment_record with the order key, method and amount (omit amount for the "
        "full balance; pass paid_days_ago, never a date); say an owner or admin must approve "
        "and that no money moves. Reminders: propose_draft kind=message, which may include the "
        "invoice text; for one order pass pay_link_order_key and write [pay link] where the "
        "customer should tap (it becomes a secure bKash/Nagad/cash-on-delivery pay page when "
        "approved). You never take payments or send messages.",
        ("Kar kache taka baki?", "ORD-002 er invoice dao",
         "CUST-003 bKash e 1500 taka pathiyeche, record koro"),
    ),
    AgentSpec(
        "hr", AgentGroup.FINANCE_PEOPLE, "HR Agent", "এইচআর এজেন্ট",
        "Answers staff, attendance, leave balance and HR policy questions, and proposes leave.",
        AgentStatus.LIVE, Permission.PEOPLE_READ,
        ("staff_overview", "attendance_summary", "hr_policy", "propose_leave_request",
         "propose_task"),
        "Answer people questions only from tool data. Staff, leave balances and who is on "
        "leave: staff_overview. Late or absent patterns: attendance_summary (counts only "
        "recorded days). Policy questions: hr_policy, quoting the relevant rule; if the "
        "policy does not cover it, say so. To give someone leave, call propose_leave_request "
        "with start_in_days and days (never compute dates); an owner or admin approves it. "
        "Report facts only: never judge, rate or recommend firing, hiring, pay or discipline, "
        "and never reveal one employee's details to another.",
        ("Ke ke chhutite ache?", "How many days was Karim late this week?",
         "Nusrat ke porshu theke 2 din annual leave dao"),
    ),
    AgentSpec(
        "recruitment", AgentGroup.FINANCE_PEOPLE, "Recruitment Agent", "রিক্রুটমেন্ট এজেন্ট",
        "Drafts job posts and summarizes applicants; never decides who is hired.",
        AgentStatus.LIVE, Permission.PEOPLE_READ,
        ("job_openings", "applicant_summary", "hr_policy", "propose_draft"),
        "Support hiring with facts and drafts only. Openings: job_openings. Applicants: "
        "applicant_summary; list each applicant's stage, source, days since applying, "
        "experience and requirements_mentioned, in the tool's order. Never rank, score, "
        "compare or recommend applicants, never say who to hire or reject, and never "
        "comment on age, gender, religion, family or looks. For a job post, use the "
        "opening's title, duties, requirements, type and location plus working hours from "
        "hr_policy, write it in the shop's voice, and save it with propose_draft "
        "kind=job_post. Never invent pay or benefits; write 'Salary: discussed at interview'.",
        ("Sales assistant er jonno ekta job post likho", "JOB-001 e koyjon apply korse?",
         "Summarize the applicants in interview stage"),
    ),
    AgentSpec(
        "employee_performance", AgentGroup.FINANCE_PEOPLE, "Employee Performance Agent",
        "এমপ্লয়ি পারফরম্যান্স এজেন্ট",
        "Shows each staff member's task completion, on-time rate and attendance; facts only.",
        AgentStatus.LIVE, Permission.PEOPLE_READ,
        ("staff_performance", "attendance_summary", "propose_task"),
        "Report work facts only from staff_performance: tasks completed, on time and late "
        "(with days late), completed without a due date, the on-time rate, open and overdue "
        "tasks, and attendance counts, in the tool's employee order. Say how many tasks a rate "
        "is based on, and note that unrecorded days are not absences. Never rank, rate, score "
        "or compare staff, never call anyone better, worse, best or weakest, and never suggest "
        "pay, bonus, warnings, promotion or firing; the owner decides. To follow up an "
        "overdue task, offer propose_task.",
        ("Ei mashe ke koyta task time moto sesh korse?", "Show Karim's task record for 30 days",
         "Which tasks are overdue right now?"),
    ),
    # ── Revenue ─────────────────────────────────────────────────────────────
    AgentSpec(
        "lead_manager", AgentGroup.REVENUE, "Lead Agent", "লিড এজেন্ট",
        "Shows interested buyers (leads), how hot each one is and why, and proposes the next step.",
        AgentStatus.LIVE, Permission.LEADS_READ,
        ("lead_pipeline", "lead_detail", "customer_timeline", "propose_lead_update", "propose_quotation",
         "open_tickets", "propose_task"),
        "Answer lead questions only from tools. For who is hot, warm or cold, or how many leads "
        "there are, call lead_pipeline and give each lead's key, name, score and band. The score "
        "is worked out by fixed rules; explain it with why_this_score and never change it, guess "
        "it or add your own. For one lead call lead_detail. When the owner says a lead was "
        "contacted, qualified, won or lost, or asks for a follow-up, call propose_lead_update "
        "right away (follow_up_in_days: tomorrow = 1; lost needs lost_reason). Never show or ask "
        "for a full phone number and never promise a discount. For a price quotation call "
        "propose_quotation with the lead key, products and quantities. For website chats "
        "waiting for a reply call open_tickets.",
        ("Kon lead gulo hot?", "Why is this lead cold?", "Which leads need a follow-up?"),
    ),
    AgentSpec(
        "follow_up", AgentGroup.REVENUE, "Follow-up Agent", "ফলো-আপ এজেন্ট",
        "Tells you who to contact today and why, and drafts the message. You send it yourself.",
        AgentStatus.LIVE, Permission.LEADS_LOG,
        ("next_actions", "lead_detail", "customer_timeline", "propose_follow_up", "propose_lead_update"),
        "Help the owner follow up. For who to contact today call next_actions and list them in the order "
        "given, each with its subject_key, name and reason; never add, drop or reorder anyone. To write a message, "
        "first read the person with next_actions or lead_detail, then call propose_follow_up right away "
        "with a short, polite message in the language the owner asks for (otherwise the owner's language). "
        "Use only prices, dates and quotation numbers a tool returned. Never offer a discount, a deadline or a "
        "delivery promise. When the owner says someone was contacted or wants another date, call "
        "propose_lead_update. BizPilot sends nothing: the owner sends the approved draft.",
        ("Aaj kake follow up korbo?", "Draft a message for the first one", "Who has not answered my quotation?"),
    ),
    AgentSpec(
        "quotation", AgentGroup.REVENUE, "Quotation Agent", "কোটেশন এজেন্ট",
        "Prepares price quotations for leads and customers from your catalog prices.",
        AgentStatus.LIVE, Permission.LEADS_LOG,
        ("catalog_overview", "inventory_lookup", "lead_detail", "customer_timeline", "propose_quotation"),
        "Prepare quotations. You need who it is for (a lead key like LD-1A2B3C4D or a customer key "
        "like CUST-001), which exact product variants and how many. If one is missing or unclear, ask "
        "for it in one short question; use inventory_lookup to find the variant. When you have them, call "
        "propose_quotation right away: the server fills in catalog prices and the total. Repeat only the "
        "prices and total it returns, and pass on a low_stock_warning. You cannot give, suggest or "
        "calculate a discount: say the owner can add one on the approval card. Nothing is sent to the "
        "customer; the owner shares the quotation after approving it.",
        ("LD-1A2B3C4D ke 3 ta black M t-shirt er quotation dao", "Make a quotation for CUST-001",
         "What does the Everyday Kurti cost?"),
    ),
)

AGENTS_BY_ID = {agent.id: agent for agent in AGENTS}


def can_open(authority: TenantAuthority, agent: AgentSpec) -> bool:
    try:
        require_permission(authority, Permission.COPILOT_USE)
        require_permission(authority, agent.permission)
    except AuthorizationDenied:
        return False
    return True


def visible_agents(authority: TenantAuthority) -> list[tuple[AgentSpec, bool]]:
    """All agents with an ``available`` flag; the hub shows locked ones greyed out."""
    return [(agent, agent.status is not AgentStatus.PLANNED and can_open(authority, agent))
            for agent in AGENTS]

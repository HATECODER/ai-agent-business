# Agent Completion Plan (18 agents)

Working rule: one todo at a time. After each todo I post a summary (what changed, tests, what to check). The next todo starts only after the owner says go.

**Starting point** (branch `feat/agent-runtime`, nothing committed yet):

| Status | Agents |
|---|---|
| Live on data | Marketing, Campaign, Task Manager, Employee Assistant, Inventory, Finance, Cash-flow, Invoice & Payment |
| Drafts only | Social Media, Content, SEO, Ads Optimization, Workflow Automation |
| Planned (no data yet) | Procurement, Appointment, HR, Recruitment, Employee Performance |

**"Complete" means** the agent:

- answers from real tenant data through tools;
- can propose its main action for approval;
- has unit tests and a two-tenant RLS test for any new table;
- has seed data and 3 eval questions (English, Bangla, Banglish);
- has been checked once against live Gemini.

## Todos

| # | Todo | Agents it completes or upgrades | Main changes | Status |
|---|---|---|---|---|
| 1 | Ship and verify the current build | All 13 working agents | Commit the branch; run against live Gemini (local or staging); fix tool-choice and language problems found; RLS tests in CI | Done (2026-12-07) |
| 2 | Platform basics | All | Configurable business date (demo date or real today); saved conversations table; Drafts library page (list, copy, archive) | Done (2026-12-07) |
| 3 | Product-level sales | Marketing, Ads, Campaign, Content | `order_items` table plus a best-sellers / slow-movers reader; campaign segments by product and customer value | Done (2026-12-07) |
| 4 | Business profile (brand voice) | Social Media, Content, SEO, Ads | `business_profile` (shop name, tone, channels, delivery and payment info) used by drafting agents; finish the Growth group | Done (2026-12-07) |
| 5 | Tasks that move | Task Manager, Employee Assistant | Task assignee and due date; proposals to complete or reassign a task | Done (2026-12-07) |
| 6 | Stock adjustments | Inventory | Approved stock-adjust proposal writing `inventory_movements` (checkpoint C09) | Done (2026-12-07) |
| 7 | Workflow rules that run | Workflow Automation | Stored rules (low stock → task, unpaid > 7 days → reminder draft, inactive → campaign draft) plus a "Run now" executor; results are proposals | Done (2026-12-07) |
| 8 | Suppliers and purchase drafts | Procurement | `suppliers`, product-supplier link, purchase-order **drafts** (never sent or paid) | Done (2026-12-07) |
| 9 | Bookings | Appointment | `services`, `appointments`; book or reschedule proposals; reminder drafts | Done (2026-12-08) |
| 10 | Real cash flow and profit | Finance, Cash-flow | `payments` table (payment dates) and variant cost price → profit and true cash-in/out | Done (2026-12-08) |
| 11 | Invoices | Invoice & Payment | Printable invoice from an order plus its line items; reminder drafts; owner-approved "record payment received" | Done (2026-12-08) |
| 12 | People foundation | HR | `employees`, attendance, leave; leave-request proposals; policy Q&A from a stored policy text | Done (2026-12-08) |
| 13 | Hiring support | Recruitment | Job openings and applicants; job-post drafts; applicant summaries (never decides hiring) | Done (2026-12-08) |
| 14 | Performance view | Employee Performance | Per-employee task completion and on-time rate from todos 5 and 12 (facts only, no ratings) | Done (2026-12-08) |
| 15 | Final evaluation and demo | All 18 | Eval set across all agents, updated demo script, full rehearsal on staging | Eval set and demo script done (2026-12-08); staging rehearsal waits for merge to main |
| 16 | BizPilot Assistant | All 18 (one entry point) | `/copilot` becomes an AI chat: a router picks an allowed agent, which answers; deterministic copilot kept as the offline fallback; assistant eval set | Done (2026-12-09) |
| 17 | CSV import with strict validation | Inventory | Content-signature checks instead of antivirus, kept preview rows, owner-approved apply (no price changes) | Done (2026-12-09) |
| 18 | Invoice pay page | Invoice & Payment, Workflow | Public pay link (bKash, Nagad, COD), customer payment claims that an owner approves, pay links in reminder drafts | Done (2026-12-09) |
| 19 | Signup and staff invites | All | New business signup, workspace switcher, invite links, members page | Done (2026-12-09) |

Order logic: verify first (1). Shared platform pieces next (2). Then data that unlocks several agents (3, 5). Then one new data area per todo (6–14). Each todo is about 3–8 hours.

## Decisions needed later

- **Todo 11 (decided 2026-12-08):** yes. "Record payment received" is allowed as a proposal that only an owner or admin can approve. Refunds, transfers and payouts stay forbidden.
- **Todo 12–14 (decided 2026-12-08):** store name, role, phone, attendance and leave; no salary or ID numbers. Owners and admins see all staff data; other staff see only their own leave balance through the Employee Assistant.

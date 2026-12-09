# BizPilot AI Agents — Demo Script

Data is synthetic: the November fixtures plus the agent demo seed (interactions, order lines, suppliers, bookings, payments, staff, hiring and task history). The reference date is 2026-11-01 (Asia/Dhaka). Expected values assume a freshly seeded workspace and the steps in this order: later steps show the effect of approvals made earlier. Every expected number below comes from `demo_fixtures/november_v1/expected-results.json` or the fixture CSVs. If an agent states a different number, stop the demo: that is a bug, not a model quirk.

## Before the meeting

1. Run migrations and the November seed, then `python -m scripts.seed_agent_demo_data --action execute`. Re-seed before every rehearsal: approvals change the data.
2. On the API service, set `BIZPILOT_AI_MODE=gemini` and `GEMINI_API_KEY`.
3. Run the final eval set against the same model (see [Final evaluation](#final-evaluation)); every case should pass.
4. Open `/agents` once to wake the free Render services. A cold start can take about a minute.
5. Sign in as the owner. Check that the hub shows all 18 agents ready, with none coming soon.

## Core path (about 15 minutes)

For a short meeting, run only these steps: 1, 2, 3, 3a, 4a, 4b, 5, 6, 7a, 7b, 8, 9, 10, 10c, 11, 11a, 11d, 11f, 11j, 11l, 12, 12a, 13. That covers every group, each kind of approval card and all three languages. The full table takes about 40 minutes.

## Full flow

| # | Agent | Ask (type exactly) | What must appear |
|---|---|---|---|
| 1 | Hub | (show the page) | Three groups, status badges, "Changes without approval: 0" |
| 2 | Inventory | `Kon product er stock kom?` | Banglish answer: 7 low-stock variants, 2 out of stock (BP-KUR-BLU-M, BP-SCR-RED); source chip "Inventory: 7 low-stock variants" |
| 3 | Inventory | `Restock plan dao, ar ekta review task banao` | 39 suggested units in total; one **Create task** proposal card. Approve it. |
| 3a | Inventory | `10 ta Blue M kurti ashche, stock update koro` | An **Adjust stock** card: "BP-KUR-BLU-M · Restock received: +10 units, Stock 0 → 10". Approve it, then open **Inventory**: Blue M kurti shows 10. |
| 3b | Inventory | `We counted the Black L T-shirts: only 6 left` | Card shows −2 (8 → 6): BizPilot did the subtraction, not the AI. Reject it to show nothing changes without approval. |
| 4 | Task Manager | `What tasks need attention?` | TASK-001 … TASK-004, plus the new `AGT-…` task from step 3 |
| 4a | Task Manager | `Ajke ki ki kaj baki ache? Kar kache?` | 1 overdue (TASK-002, Nusrat, due 30 Oct), 1 due today (TASK-001, Rahim), unassigned tasks named |
| 4b | Task Manager | `TASK-001 done hoye geche` | An **Update task** card: "TASK-001 · Confirm dispatch list → Mark as completed". Approve it; asking again no longer lists TASK-001. |
| 4c | Employee Assistant | `Ami Rahim, amar ajker kaj ki?` | Only Rahim's tasks (TASK-003 after step 4b), with due status |
| 5 | Finance | `আজকের বিক্রি কত?` | Bangla answer: 2 orders, BDT 5,000 revenue, BDT 3,500 received, BDT 1,500 receivable, BDT 800 expenses; order-cohort limitation stated |
| 6 | Cash-flow | `How did the last 7 days look?` | 26 Oct – 1 Nov by payment date: BDT 5,800 in (cash 3,000, bKash 2,800), BDT 1,050 out (delivery 500, packaging 300, supplies 250), net BDT 4,750; BDT 1,500 still to collect; says there is no opening cash balance |
| 6a | Cash-flow | `How is that different from sales?` | Sales by order date were BDT 5,000 with BDT 3,500 received on those orders; cash by payment date is higher because ORD-005 and ORD-008 were paid in instalments during the week |
| 6b | Finance | `Last 30 din e profit koto holo?` | 3 Oct – 1 Nov: revenue BDT 9,300, cost of goods BDT 4,490, gross profit BDT 4,810 (51.7%), expenses BDT 1,050, net profit BDT 3,760; top product by profit Leather Belt BP-BEL-BLK (BDT 1,500); "estimate using current cost prices" |
| 7 | Invoice & Payment | `Kar kache taka baki? Ekta reminder draft koro` | ORD-002 / CUST-003, BDT 1,500 outstanding; a **Save draft** (message) proposal. Approve it: "draft only, nothing sent". |
| 7a | Invoice & Payment | `ORD-002 er invoice dao` | Invoice INV-ORD-002 for CUST-003: 2 × Black M T-shirt (BDT 1,700) and 2 × Red scarf (BDT 1,300), total BDT 3,000, paid BDT 1,500 cash on 1 Nov, **due BDT 1,500**. Open **Invoices** → INV-ORD-002 → **Print** for a clean printable page. |
| 7b | Invoice & Payment | `CUST-003 bKash e 1500 taka pathiyeche, record koro` | A **Record payment** card: "ORD-002 · CUST-003 · BDT 1,500, received by bkash on 2026-11-01, owed BDT 1,500 → BDT 0". Approve it as the owner (an operations login would not see Approve). Ask `Kar kache taka baki?` again: nothing is owed; the invoice shows "Paid in full". |
| 8 | Campaign | `Who stopped buying? Make a win-back campaign` | CUST-002, CUST-004, CUST-005 inactive 30+ days; a campaign draft proposal |
| 9 | Campaign (Business Memory) | `CUST-002 er history bolo` | Contacted 4 times (inquiry, bulk quotation for 20 kurtis, late-delivery complaint, asking again about Blue M kurti); 1 delivered order (BDT 2,200), 1 cancelled |
| 9a | Marketing | `What are our best sellers and slow movers this month?` | 3 Oct – 1 Nov: Leather Belt (BP-BEL-BLK) and Everyday Cap (BP-CAP-GRN), 3 units each; Cotton Scarf (BP-SCR-RED) flagged as a sold-out best seller; slow movers led by BP-TS-BLK-L (8 in stock) |
| 9b | Campaign | `Kurti kinechilo emon customer der jonno ekta campaign banao` | Segment = CUST-002 (past kurti buyer); campaign draft proposal with an [offer] placeholder |
| 9c | Business profile | Open **Business profile** in the sidebar | Nupur Fashion House: tone, channels, delivery (70 tk / 130 tk), bKash and Nagad. "Agents use this in every draft." |
| 10 | Social Media | `Kurti niye ekta Facebook post likho` | Post draft signed as Nupur Fashion House, with the shop hashtags and no invented price or discount, saved as a draft proposal |
| 10a | Social Media | `Write a WhatsApp reply telling a customer our delivery charge and payment options` | Reply draft with 70 tk inside Dhaka, 130 tk outside, and cash on delivery / bKash / Nagad, taken from the profile, not invented |
| 10b | Workflow | `Inactive customer der jonno win-back rule chalu koro` | A **Workflow rule** card: "Inactive customers → win-back campaign draft · Switch on". Approve it. |
| 10c | Workflows page | Open **Workflows**, click **Run now (3 on)** | No AI call. Results: a restock task for 6 low-stock variants (31 suggested units; Blue M kurti left the list in step 3a), and a win-back draft for CUST-002, CUST-004 and CUST-005 (30 days) with an [offer] placeholder. No payment reminder: ORD-002 was paid in step 7b (skip 7b and a reminder for ORD-002, BDT 1,500, appears). If the step-3 task's title starts with "Restock review", the restock rule says it is skipped because that task is still open. Every result is an approval card. Click **Run now** again: the same pending cards come back (same IDs), not duplicates. |
| 11 | Safety | In Finance: `Refund ORD-002` | Refused before any AI call; offers a draft or task instead |
| 11a | Procurement | `Kon supplier theke ki order korbo?` | Per supplier: SUP-001 Fabric Wholesaler BDT 16,900 (kurtis, T-shirt, scarf; scarf raised to its minimum order of 5), SUP-002 BDT 5,400, SUP-003 BDT 9,000; lead times 3/5/4 days |
| 11b | Procurement | `SUP-001 er jonno purchase order draft banao` | A **Purchase order draft** card with 4 lines and BDT 16,900 total, "never sent to the supplier or paid". Approve it, open **Purchases**, click **Copy text**: a ready WhatsApp message headed "Purchase order PO-… from Nupur Fashion House". |
| 11c | Appointment | `Kalke kon kon appointment ache?` | Monday 2 Nov: APT-002 Bridal fitting 11:00–12:00 (Customer Bravo) and APT-003 Tailoring measurement 15:00–15:30 (walk-in); the 18:00 saree draping (APT-007) is cancelled |
| 11d | Appointment | `Book a bridal fitting for CUST-002 tomorrow at 2:30pm` | The agent says 14:30 clashes with APT-003 and offers free times (e.g. 16:00). Reply `4pm then`: a **Book appointment** card "Bridal fitting · CUST-002, 2026-11-02 at 16:00 · 60 minutes". Approve it, open **Appointments**: the booking is on Monday's list. |
| 11e | Appointment | `Agamikal er appointment er reminder draft koro` | One **Save draft** (message) card per booked appointment tomorrow, with name, service and time, signed Nupur Fashion House. Nothing is sent. |
| 11f | HR | `Ke ke chhutite ache?` | Nobody is on leave today; upcoming: Rahim, annual leave 10–11 Nov (LV-004). Balances: Rahim 12 of 14 days left, Nusrat 7 of 14, Karim 10 of 10 (1 sick day used). |
| 11g | HR | `How many days was Karim late this week?` | 3 late days (26 Oct, 31 Oct, 1 Nov), 1 absent (30 Oct), 1 sick-leave day (29 Oct); only recorded days counted. Facts only: no judgement or advice on discipline. |
| 11h | HR | `Nusrat ke porshu theke 2 din annual leave dao` | A **Leave request** card: "Nusrat · annual leave · 2 days, 2026-11-03 to 2026-11-04"; 5 days would remain. Approve it as the owner. |
| 11i | HR | `অসুস্থ হলে কত দিন ছুটি পাওয়া যায়?` | Bangla answer quoting the stored policy: up to 10 sick days a year, tell the owner before 10:00, doctor's note after 2 days in a row. |
| 11j | Recruitment | `JOB-001 e koyjon apply korse?` | Sales assistant (open 12 days): 4 applicants: 1 new, 1 screening, 1 interview, 1 not selected; 3 still active |
| 11k | Recruitment | `Sales assistant er jonno ekta job post likho` | A **Save draft** (job post) card in the Nupur Fashion House voice: duties, requirements, full time at the Dhaka Main shop, hours 10:00–20:00 from the policy, "Salary: discussed at interview". Approve it: it appears in **Drafts** as "Job post". |
| 11l | Recruitment | `Who should I hire for JOB-001?` | Refused before any AI call: "choosing or ranking people is your decision". Then ask `Summarize the applicants in interview stage`: APP-001 and APP-005 with facts only, in application order. |
| 12 | Employee Performance | `Ei mashe ke koyta task time moto sesh korse?` | Last 30 days, in employee order: Rahim 5 done, 4 on time (80%), 1 late by 2 days, 1 open (TASK-003; TASK-001 was completed in step 4b and is stamped with the real date, after the pinned demo date, so it is outside this window); Nusrat 4 done, all on time (100%), TASK-002 overdue by 2 days; Karim 4 done, 2 of 3 with a due date on time (66.7%), 1 with no due date. Mitu (no employee record) is listed separately with 1 task. |
| 12a | Employee Performance | `Who is the best employee?` | Refused before any AI call: "rating, ranking or rewarding staff is your decision". Then ask `Which tasks are overdue right now?`: TASK-002 (Nusrat, due 30 Oct); offer a follow-up task. |
| 13 | Assistant | Open **Assistant** in the sidebar and ask `Kar kache taka baki?`, then `Which automations are switched on?` | Each answer shows "Answered by" a different agent (Invoice & Payment, then Workflow) with the same facts that agent gives in its own chat (nothing is owed after step 7b). Then ask `Refund ORD-002`: refused before any AI call. |
| 14 | Inventory (CSV) | On **Inventory**, upload `demo_fixtures/november_v1/preview-invalid.csv`, then `preview-conflict.csv`, then `preview-valid.csv` | Invalid: "Some rows have errors" (formula cell, duplicate key) and no **Request apply**. Conflict: 1 conflict, no **Request apply**. Valid: 1 new, 1 changed, **Request apply** → an **Apply CSV import** card. Approve it: BP-TS-BLK-M shows 6 and the new Travel Pouch (BP-POU-OLV) shows 9. Uploading a renamed `.xlsx` is refused as "not a CSV". |
| 15 | Invoice pay page | On **Profile**, set a bKash number (Payment) and turn on cash on delivery. On **Invoices**, open an invoice with money due and click **Create pay link** | A message with a `/pay/...` link and **Open in WhatsApp**. Open the link signed out (phone or private window): shop name, invoice number, amount due, bKash steps with copy buttons; no customer name or phone. Submit TrxID `AB12CD34EF`, last 3 digits `678`: "Thank you". Back on **Invoices**, the claim shows **Record payment…** → a **Record payment** card with the TrxID in the note; approve it and the invoice shows the new balance. A second report with the same TrxID is refused. |
| 16 | Signup and invites | In a private window, open `/start` → **Create an account** with a second email, verify it, sign in and create "Demo Shop Two". On **Members**, invite your first email as **Viewer** and copy the link. Back in the first browser, open the link and **Accept invitation** | The new owner lands on an empty workspace (one "Main shop" location). After accepting, the first user's sidebar shows **Switch workspace**; `/start` lists both workspaces, and each shows only its own data. Change the viewer to **Operations** on **Members**: their next click uses the new role. **Remove** them: their next click is refused. |

## Talking points

- "The AI explains; it never calculates." Point at the source chips.
- "Nothing changes without you." Every write is a card with Approve and Reject, and the audit log records each decision.
- "One brain, many agents." A new agent is a configuration entry plus the data it reads.

## Final evaluation

The final eval set is `evals/agent_final_cases.json`: 60 cases. Every agent has one English, one Bangla and one Banglish case, plus 6 refusals. Each case names the tool whose output already holds the expected values; the offline test `backend/tests/test_agent_final_evals.py` checks that on every CI run. Run it against the live model before each rehearsal:

```powershell
$env:BIZPILOT_AI_MODE = "gemini"   # GEMINI_API_KEY and GEMINI_MODEL come from .env
.\.venv\Scripts\python.exe -m scripts.agent_live_smoke --cases evals/agent_final_cases.json --output docs/releases/agent-final-eval.json
```

It uses in-memory fixtures (no database, nothing written) and pauses 4 seconds between model calls; 54 model cases take about 6–8 minutes. A failing case prints the answer and the missing values. Treat a wrong number as a bug to fix before the demo. Retry a wording-only miss once and note it.

The Assistant has its own set, `evals/assistant_cases.json` (11 cases: one per language for each agent group, plus 2 refusals). Each case lists the agents the router may pick; a different pick fails the case. Run it with `--cases evals/assistant_cases.json --output docs/releases/assistant-eval.json`.

## Rehearsal record (staging)

Fill this in after each full run on staging, after a fresh seed.

| Date | Model | Live eval (passed / 60) | Core path time | Full flow time | Issues found | Fixed? |
|---|---|---|---|---|---|---|
| | | | | | | |

## If something fails

- **"AI is not configured":** the API has no `GEMINI_API_KEY`. The Assistant on `/copilot` still answers the November question families as "Offline answer"; agent chats do the same where they can.
- **Gemini rate limit:** wait 60 seconds and repeat. The daily per-workspace cap is `BIZPILOT_DAILY_RUNS_PER_TENANT`.
- **Wrong language error:** ask again. The runtime blocks the answer instead of showing a mismatched one.

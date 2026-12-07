# BizPilot master delivery plan and three-day progress checkpoints

Baseline audit: 12 October 2026, Asia/Dhaka. Execution materials updated
14 October 2026.
Status: proposed execution plan; documentation only. Future feature activation,
spending, real-data intake and deployment require their applicable approval.
Demo freeze: `4831d0ff3f39931fab2e260d54c1da9ab53cbf55`.

## 1. Goal and document authority

Deliver a useful, supportable merchant platform, beginning with inventory and
tasks, one validated data source, bounded Copilot and human approvals. Expand
the 18 capabilities only after their data, quality, permission and operating
requirements pass. One shared platform remains the architectural direction.

This is the single progress dashboard and checkpoint order going forward.
It consolidates, rather than discards, the existing plans:

| Source | Continuing role |
|---|---|
| [Production plan](PRODUCTION_PLAN.md), sections 3, 12, 16–17 | Long-term architecture, capability roadmap and production release gates |
| [Teammate A-to-Z](TEAMMATE_A_TO_Z_PLAN.md), sections 5, 9–10 | Capability contracts, teammate onboarding and staged product scope |
| [Commercial plan](COMMERCIAL_PRODUCT_PLAN.md) | R1 merchant journeys and commercial acceptance requirements |
| [Three-day TODO](THREE_DAY_TODO.md) | Historical Streamlit/SQLite evaluation track; open hosted gates are not silently marked complete |
| [November plan](ONE_WEEK_PLAN.md) | Approved, frozen synthetic demonstration and T-6 through T meeting preparation |
| [Post-demo plan](docs/POST_DEMO_PILOT_PLAN.md) | Detailed restricted inventory pilot, budget and security control mapping |
| [Security contract](SECURITY_REQUIREMENTS.md) | Mandatory stage/feature controls and exception rules |
| [Decision 0002](docs/decisions/0002-commercial-r1-foundation.md) | CSV-first inventory source, roles and connector selection gate |

Approved security/data/scope decisions take precedence over a proposed delivery
date. Changes to those decisions require an explicit recorded amendment. This
document governs review cadence; older week estimates remain staffing-dependent
estimates, not simultaneous promises. Changes to the frozen November product
remain limited to confirmed demo blockers. Future work uses a separate branch
and isolated testing before any feature activation.

## 2. How much is actually finished?

There is no defensible overall percentage: the roadmap has no agreed weighted
effort denominator, and a demo feature is not a production capability. Use the
following specific completion statements instead.

| Track | Evidence-based status | What remains |
|---|---|---|
| Restricted local prototype | Implemented; local tests and earlier live-model evaluation recorded | Historical hosted persistence/browser/load gates in THREE_DAY_TODO remain open unless explicitly retired |
| Phase 1A–1G foundation | Implemented for existing paths | Complete onboarding, tenant lifecycle, operational controls and new-path security for R1 |
| Phase 1H | Restricted staging evidence and approval recorded | This does not verify every future tenant/data/job path |
| November Days 1–15 | 15/15 checkpoints owner-approved for reduced synthetic scope | Independent teammate review, actual-device human rehearsal and meeting preparation |
| Commercial R1 | Partial foundation; no completed real-merchant production acceptance | Inventory writes/import, tasks UI, source integration, operating controls and pilot |
| Full 18-capability production platform | No capability is certified production-ready by this audit | Capability-specific contracts, implementation, evaluation and release evidence |

Production-plan section 17 mapping:

| Phase | Current completion classification | Existing work | Missing production exit evidence |
|---|---|---|---|
| A: discovery/design | Partial | Product, role, source and threat-model documents | Three merchant interviews, named pilot, signed scope, approved data/metrics/budget |
| B: platform foundation | Partial | Next.js, FastAPI, Auth0, PostgreSQL/RLS, Redis sessions, CI | Tenant onboarding/invites/admin separation, comprehensive audit, verified durable recovery and ops |
| C: reliable data | Partial, synthetic only | Seeded inventory/business facts; preview parser/scanner adapter | Enabled secure import/apply, durable jobs, real-source reconciliation, connector gates |
| D: user workflow | Partial | Inventory search/filter and read-only five-question Copilot | Product/location editing, stock movements, tasks/approval UI and independent merchant journey |
| E: AI hardening | Partial in local prototype/demo | Deterministic routing, bounded local model tools, multilingual samples | Tenant AI gateway, usage ledger, provider policy, broader predeclared evaluation and operational limits |
| F: controlled launch | Not accepted | Staging and demo runbooks | Real merchant shadow pilot, alerts, restore/incident/load evidence, support ownership and signoff |

A-to-Z section 10 mapping: Stage 0 restricted staging work has progressed past
the old pending list; Stage 1 synthetic demonstration is approved; Stage 2 R1
remains partial; Stage 3 capability waves remain future scope. The proposed
task-write path in that older demonstration outline was narrowed to review-only
by the approved November scope, so it is not counted as delivered task execution.

## 3. Baseline evidence register and limits

These are recorded prior results, not fresh tests rerun for this planning task.

| Evidence | Recorded result | What it does not establish |
|---|---|---|
| [Day 15 record](docs/NOVEMBER_DEMO_DAY15_RESULT.md) | 171 tests passed, 11 skipped; 19 frontend tests; build/typecheck passed | Skipped tests are not passes; tests do not certify the entire roadmap |
| [Day 14 record](docs/NOVEMBER_DEMO_DAY14_RESULT.md) | Two authenticated walkthroughs plus three viewport checks passed | Human usability, all devices, sustained load or narrated video quality |
| [Day 11 record](docs/NOVEMBER_DEMO_DAY11_RESULT.md) | 15/15 deterministic route/language cases | Open-ended model accuracy or independent linguistic evaluation |
| [Earlier model review](docs/releases/2026-10-08-v3-human-review.md) | Local prototype 17/18 holdout and 26/26 regression recorded | Production web AI gateway, broad safety or billing reconciliation |
| [Recovery procedure](docs/NOVEMBER_DEMO_RECOVERY.md) | Synthetic reconstruction/rollback instructions | Executed managed PostgreSQL/object backup restore, measured RPO/RTO |
| [Final freeze CI](https://github.com/HATECODER/ai-agent-business/actions/runs/38237441419) | Success recorded for freeze commit | Independent proof of Render serving that exact commit |
| Current source inspection | Inventory, workspace, preview/errors and Copilot routes; migrations 0001–0005 | An enabled hosted preview or live inventory mutation endpoint |

Code references: [API](backend/app/main.py), [Copilot](backend/app/copilot.py),
[import foundation](backend/app/inventory_import.py),
[browser rehearsal](apps/web/e2e/november-demo-rehearsal.spec.ts).

Important corrections for teammate reporting:

- HTTP 200 is route reachability, not proof of a deployment SHA or authenticated correctness.
- A 65-second timeout is an allowance, not an availability guarantee or cold-start measurement.
- A disabled preview verifies the disabled state; successful scanning, enabled rendering and purge need separate evidence.
- Synthetic reconstruction is not full customer-data backup/restore.
- Local task/campaign proposals do not imply those writes exist in the merchant web app.
- Finance and customer demo fixtures do not authorize collecting real finance/customer data.

## 4. Three-day review cadence

Review every three **calendar days**, including when blocked. Proposed first
reviews are 15, 18, 21, 24, 27 and 30 October 2026 if work begins on 13 October.
Confirm actual team availability at C01. Each review reports progress even if
the deliverable is unfinished; completion gates are never weakened to fit dates.

One student developer at 15–20 hours/week has about 6–9 development hours per
three-day interval. Large checkpoints below therefore span multiple review
intervals. Their effort estimates are focused engineering hours, excluding
waiting for funding, merchant feedback or external review. Re-estimate after
C03 using measured throughput. No full R1 completion date is committed here.

At each review, demonstrate for 5 minutes, inspect evidence for 5 minutes, then
record the decision and next work for 5 minutes. Assign: Owner (O), Developer
(D), independent Reviewer (R), and Operator/support owner (S). One person can
cover several roles; independent review should not be performed by the author.

Statuses: NOT STARTED, IN PROGRESS, BLOCKED, READY FOR REVIEW, ACCEPTED.
Record implementation, tests and deployment separately. A failed gate keeps
the same checkpoint open through the next three-day review; it does not restart
completed setup. Dependent activation waits; unrelated documentation/local
synthetic work can continue.

Proposed initial reviews:

| Review | Date | Demonstrable target, not promise |
|---|---|---|
| R01 | Oct 15 | C01 owner/reviewer/date/budget record and first discovery materials |
| R02 | Oct 18 | C02 interview findings available so far; no fabricated interviews |
| R03 | Oct 21 | C02 completion or blocker; C03 source/field contract draft |
| R04 | Oct 24 | C03/C04 gap and resource decisions; earliest eligible local implementation |
| R05 | Oct 27 | Actual next eligible checkpoint with code/demo/evidence |
| R06 | Oct 30 | Progress decision and November preparation readiness |

Continue the same +3-day cadence afterwards. The meeting's existing T-6 to T
checklist runs alongside this schedule and takes priority for the frozen demo.

## 5. Ordered implementation checkpoints

All estimates are provisional remaining effort after baseline reuse. Start
only after listed dependencies and user approval for that scope. Every row
must satisfy the common acceptance rules in section 6.

### A. Decide the pilot and close foundation gaps

| ID | Dependency / effort | Deliverable to show teammate | Evidence needed to accept | Owner |
|---|---|---|---|---|
| C01 | Now; 3–5h | Named owners, meeting date, budget cap and frozen-demo index | Owner decisions recorded; actual human rehearsal scheduled | O/R |
| C02 | C01; 6–12h plus interviews | Three merchant workflow maps and system/export comparison | Real interview notes, ranked pain points, current workflow time | O/R |
| C03 | C02; 6–10h | One-merchant inventory pilot contract and field dictionary | Source of truth, success targets, allowed/excluded data, support and stop conditions approved | O/D |
| C04 | C03; 8–16h | Requirement/evidence register and priced resource choices | Applicable SEC IDs, privacy/processor/region/retention review assigned; funded or explicit blocked decision | D/O |
| C05 | C04; 12–24h | Pilot environment and recovery demonstration | Separate credentials, migration safety, isolated restore of representative DB/objects, measured recovery | D/R |
| C06 | C05; 16–32h | Invite/member/role journey and restricted operator access | Role revocation, last-owner protections, applicable MFA/reauth and two-tenant tests | D/R |
| C07 | C05–06; 12–24h | Audit view, alert delivery and support/incident walkthrough | Redacted attributable audit, monitoring tests, rollback/disable exercise, named support contact | D/S |

### B. Deliver the restricted inventory pilot

| ID | Dependency / effort | Deliverable to show teammate | Evidence needed to accept | Owner |
|---|---|---|---|---|
| C08 | C03–07; 16–28h | Product/variant/location management with business labels | Permissions, tenant uniqueness, validation and accessible basic form journey | D/R |
| C09 | C08; 16–28h | Single stock adjustment and immutable movement history | Transaction, concurrent update, before/after, reason, idempotency and reversal tests | D/R |
| C10 | C04–07; 12–24h, funding gate | Private quarantine/scanner test environment | Fresh signatures, clean/rejected file, outage fail-closed, resource/streaming limits | D/R |
| C11 | C08–10; 16–28h | Enabled synthetic CSV preview showing every classification | Real enabled-path rendering, XSS/formula protections, rates, file bounds and two-tenant tests | D/R |
| C12 | C09/C11; 20–36h | Exact-batch approval and apply workflow | Expiry, current permission/version check, duplicate click, transactional/idempotent effect and audit | D/R |
| C13 | C12; 16–28h | Import restart/recovery, purge and safe error report | Crash/retry reconciliation, no partial silent write, download isolation, retention/purge evidence | D/R |
| C14 | C05–13; 8–16h | Complete restricted pilot readiness dossier | Privacy/data approval, restore, scans, threat review and all enabled feature gates pass | O/R |
| C15 | C14; 8–16h plus 2-week observation | One merchant completes two supervised import/review cycles | Source reconciliation, unaided journey, support/cost metrics and merchant feedback | S/R |
| C16 | C15; 4–8h | Restricted pilot go/no-go report | Signed acceptance or explicit blockers; decide stop/extend/next scope | O/R |

C16 is a restricted inventory pilot milestone, not full commercial R1. All
uploaded real files remain blocked until the complete Decision 0002 gate,
including SEC-INP-005–007 and SEC-ACT-006, passes. A synthetic preview development
checkpoint does not authorize real merchant upload. Funding absent means local
synthetic development only; the frozen hosted preview stays disabled.

### C. Complete commercial R1 in separately approved increments

| ID | Dependency / effort | Deliverable to show teammate | Evidence needed to accept | Owner |
|---|---|---|---|---|
| C17 | C16; 16–28h | Tasks list/create/assign/status UI | Tenant/role checks, due-date semantics, concurrent updates and audit | D/R |
| C18 | C17; 20–36h | Internal task proposals/approvals with durable outbox/jobs | Exact payload, revoked approver, expiry, retry/replay and crash-after-commit tests | D/R |
| C19 | C02/C16; 6–12h | One connector selection/access contract | Signed merchant, sample, read scopes, source ownership and deletion/uninstall decision | O/D |
| C20 | C19; 24–40h | Scoped connector credentials and first read-only backfill | Token isolation/revocation, least privilege, rate handling and source mapping | D/R |
| C21 | C20; 24–40h | Webhook/polling reconciliation and freshness UI | Signature, duplicate/out-of-order/delete/retry/outage scenarios converge | D/R |
| C22 | C21; 16–28h | Real operating summaries and permitted customer segments | Separate domain/data approval, exact finance definitions, reconciliation and minimization | D/R |
| C23 | C18/C22; 12–24h | Unsent campaign draft with permitted audience | Consent/suppression contract, current role checks, no implicit delivery | D/R |
| C24 | C18/C22; 20–36h | Tenant Copilot gateway, evidence links and usage budget | Reviewed provider/data terms, tool permissions, hard usage bounds, outage behavior | D/R |
| C25 | C24; 20–32h | Predeclared multilingual/adversarial evaluation report | Fixed cases, held-out quality results, failures retained, independent human language review; apply production-plan benchmark gate | D/R |
| C26 | C17–25; 20–36h plus independent review | R1 release candidate and operational exercises | Applicable DAST/dependency/artifact scans, restore/incident/load tests; no blocking findings | D/R/S |
| C27 | C26; 12–24h plus 2–4-week observation | Approved 3–5-merchant shadow rollout | Isolation, usability, cost, reliability/support and merchant signoff measured | O/S/R |
| C28 | C27; 6–12h | Commercial R1 acceptance and next-wave decision | All must-ship contracts reconciled, remaining gaps explicitly block or approved out of scope | O/R |

An approved CSV-only controlled pilot does not complete the full R1 connector
requirement. If no suitable connector merchant exists, C19 onward remains
blocked or the commercial scope must be explicitly amended. Likewise a
deterministic Copilot pilot does not complete a production model gateway gate.

Capacity reality: C01–C16 sums to roughly 179–335 focused hours before waiting
and rework. At 15–20h/week that is roughly 9–23 working weeks, plus observation
and external dependencies. The earlier 12-week narrow-pilot estimate is an
optimistic planning scenario within that range, not a deadline. C17–C28 adds
roughly 196–348 hours plus observation and independent review. Do not import the
14–18-week multi-engineer R1 estimate into this student's part-time calendar.

## 6. Common quality and compliance gate for every checkpoint

Each checkpoint record contains: ID/status, owner/reviewer, intended user
outcome, source commit, environment and deployed SHA if verified, changed
behavior, exact command/result or human observation, gaps, resource use and next
decision. No credentials, cookies, personal files or raw customer data in Git.

Completion requires all applicable conditions:

1. Acceptance assertions execute on the enabled path; skip/fail/not-run are explicit.
2. Business facts use deterministic code and approved source/date/currency definitions.
3. New endpoints/data/jobs enforce current tenant and role authority; UI hiding is insufficient.
4. Changed behavior has relevant positive/negative tests and required repository/CI checks.
5. Independent reviewer can reproduce the demonstrated result and understands limitations.
6. Rollback/reversal/disable and operational ownership exist for the enabled risk.
7. Product Owner records acceptance; deployment/spend/data authorization is explicit where required.

Use the internal [SEC requirements](SECURITY_REQUIREMENTS.md), not invented
compliance badges. At C04 check applicable jurisdiction, contract and processing
obligations using current authoritative sources and qualified advice before
real data. Record retention/export/deletion, processors/regions, support access,
incident responsibilities and merchant processing permission. This planning
audit is not a legal or security certification.

Block enabled releases for secrets, auth bypass, cross-tenant exposure,
unauthorized writes, wrong stock/money or required missing recovery/security
evidence. Apply the security contract's limited exception process only where
allowed. Unfunded future controls may stay deferred only with the feature off.

Avoid repeated setup: reuse unchanged evidence with its commit and scope;
rerun affected checks after changes, failures or a concrete remaining risk.
Capture one fresh session for a batch when required, then remove it. Do not
rotate secrets, reseed, redeploy or rerun broad suites merely for a review date.

## 7. The 18 capabilities: present status and release order

No row below is claimed production complete. Shared foundation is reusable work,
not eighteen completed agents.

| Capability | Present evidence | Future gate / wave |
|---|---|---|
| Inventory | Deployed synthetic read/filter/restock demo | C08–16, then R1 acceptance |
| Task Manager | Local prototype writes; staging task read summary | C17–18; merchant UI/permissions/jobs |
| Workflow Automation | Bounded local patterns only | After R1; trigger/job/approval reliability |
| Procurement | Demo restock proposal only | Supplier source and PO draft gate; ordering separately reviewed |
| Finance | Synthetic deterministic summary | C22; approved real domain/source and reconciliation |
| Cash-flow | No production evidence | Dated cash ledger, definitions and forecast evaluation |
| Invoice/Payment | No production evidence | Read-only ledger/status first; money movement HIGH_RISK |
| Marketing | Local inactive-customer/campaign foundations | Approved data/consent and C22–23 |
| Content | No deployed production evidence | Approved catalog/brand data and reviewed drafts |
| Campaign | Local draft foundation only | C23; sending separately gated |
| Social Media | No production evidence | Draft-first wave; publishing separate approval |
| SEO | No production evidence | Validated demand and authoritative site/search source |
| Appointment | No production evidence | Calendar access, conflict/idempotency and consent |
| Employee Assistant | No production evidence | Restricted document ACL and retrieval/privacy gate |
| HR | No production evidence | Separate sensitive-data scope and qualified domain review |
| Recruitment | No production evidence | Candidate consent, fairness/human-review controls |
| Ads Optimization | No production evidence | Read-only first; budget changes HIGH_RISK |
| Employee Performance | No production evidence | Fairness, contestability, privacy review; may remain deferred |

Retain A-to-Z waves: Inventory/Tasks → Workflow/Finance/Procurement drafts →
Growth/content/channel drafts → employee support/HR/recruitment → selected
Ads/performance features only if justified. Before each wave create a bounded
capability contract and repeat the same three-day reporting process. Do not
assign credible shipping dates to all eighteen before staffing, source access
and pilot results exist. Original 9–15-month and 24+-month ranges remain scenario
estimates, not commitments.

## 8. Teammate progress report template

Copy [the checkpoint template](docs/CHECKPOINT_REVIEW_TEMPLATE.md) for each
review. Store only redacted evidence in a dated report. The evidence index
should distinguish historical recorded results from tests executed that day.

At each review tell the teammate: what they can try now; what changed since
last review; the evidence; what still fails or is blocked; the next three days'
smallest deliverable. Show a screen or artifact, including a useful failure
state where relevant. A document is the legitimate deliverable for discovery
and privacy checkpoints; don't invent UI changes to show activity.

Measure accepted checkpoints by track, open blockers, acceptance assertions
passed/failed/skipped and actual effort/support cost. Do not calculate total
product completion by counting unequal checkpoints or test cases.

## 9. Current next action

C02 is current: complete three real merchant interviews and compare their
workflow/source evidence. C01 assigned the reviewer/operator, meeting date and
budget cap and prepared the interview/reporting materials. C02/C03 validate the merchant
need before new infrastructure or broad implementation. The frozen November
demo remains available for this discovery process.

C01 preparation and the first review record are available in
[`docs/checkpoints/2026-10-15-R01-C01.md`](docs/checkpoints/2026-10-15-R01-C01.md).
Discovery materials are in [`docs/discovery`](docs/discovery). Owner-supplied
decisions and reviewer availability completed C01 on 2026-10-14. C02 interview
results remain uncollected and
must not be inferred from synthetic demo evidence.

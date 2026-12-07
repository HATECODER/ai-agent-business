# BizPilot: November demo to controlled merchant pilot

Prepared: 2026-10-12 (Asia/Dhaka)
Status: proposed continuation; planning only, no feature activation or spending authorized
Frozen November candidate: `4831d0ff3f39931fab2e260d54c1da9ab53cbf55`

## 1. Purpose and relationship to existing plans

The [master delivery plan](../FINAL_DELIVERY_PLAN.md) now provides the canonical
three-calendar-day review cadence and capacity-based checkpoint estimates.
The weekly schedule below remains a preliminary scenario; funding, measured
effort and acceptance gates determine actual progression.

Next outcome: demonstrate the frozen product, validate demand, then qualify a
small CSV-first inventory pilot with one named merchant. Expand only after
evidence and the corresponding security gates pass.

This document continues [ONE_WEEK_PLAN.md](../ONE_WEEK_PLAN.md); it does not
reopen completed Days 1–15 or replace their accepted synthetic-data scope.

| Existing contract | How this continuation follows it |
|---|---|
| [November acceptance](NOVEMBER_DEMO_ACCEPTANCE.md) | Preserve the frozen demonstration; only confirmed demo blockers justify changes |
| [Security requirements](../SECURITY_REQUIREMENTS.md) | Apply BUILD, PILOT, PRODUCTION and feature gates at the relevant stage; no certification claim |
| [Decision 0002](decisions/0002-commercial-r1-foundation.md) | CSV-first inventory, fixed roles and merchant source of truth |
| [Commercial product plan](../COMMERCIAL_PRODUCT_PLAN.md) | Discovery, tenant foundation, human data management, one validated connector, bounded Copilot and controlled launch |
| [Production plan](../PRODUCTION_PLAN.md) | Preserve the wider production roadmap and 18-capability vision; do not describe this small pilot as commercial R1 completion |
| [Recovery procedure](NOVEMBER_DEMO_RECOVERY.md) | Synthetic reseeding is demo recovery; real merchant records require verified backup and restore |

Where these documents differ, the approved November scope governs the frozen
demo, the security contract governs release gates, and Decision 0002 governs
the first real-data contract. Record a reviewed decision before changing those
boundaries. Current runtime code and executed evidence determine implementation
status; historical checkboxes alone do not establish production readiness.

## 2. Budget and staffing assumptions

- Product Owner: merchant selection, scope, budget, data permission and release decisions.
- Developer: implementation, targeted tests, deployment and evidence.
- Independent teammate: fact checking, accessibility/usability review and acceptance.
- Operator/support owner: presentation, support contact and incident coordination.
- Qualified privacy/legal adviser: applicability and contract review before relevant real-data use.

One person may cover several roles, but the independent review should be done
by someone other than the implementer. Assign actual names in checkpoint P0.

Default additional recurring spend is zero until the owner approves a monthly
cap. Use existing tools and synthetic fixtures for planning and local work.
ClamAV software availability does not remove hosting, maintenance or signature
update costs. A local scanner can support development tests; it does not satisfy
availability for a hosted merchant upload service.

Before provisioning, record a dated quote for hosting, session persistence,
private scanning, backups/storage and monitoring, plus usage limits and the
person paying. Do not rely on old provider price estimates. If funding is
unavailable, remain at the demonstration/discovery stage with uploads disabled.

## 3. Schedule and approval checkpoints

T = confirmed November meeting date. W1 starts after the meeting, pilot scope
approval and required resources are available. Estimates assume one developer
working 15–20 focused hours/week with timely reviewer access. They are planning
ranges, not delivery guarantees; funding and merchant response delays add time.

| Checkpoint / time | Work | Owner | Deliverable and exit condition |
|---|---|---|---|
| P0 / next 1–2 working days | Assign reviewer/operator, meeting date, current budget cap and candidate reference | Product Owner | One named decision record; no infrastructure purchase needed |
| P1 / 3–5 working days before T-6, as available | Interview at least three merchants; list systems, exports, pain points and current task time | Owner + reviewer | Discovery notes without unnecessary personal data; one prioritized workflow |
| T-6 to T | Execute the existing seven-day preparation schedule below | Operator + developer + reviewer | Human rehearsal, usable fallback, meeting and feedback |
| P2 / first 2–3 working days after T | Assess feedback; choose stop, more discovery or one-merchant pilot | Owner | Written scope, success measures, budget/data decisions and go/no-go |
| P3 / W1–W2 | Audit applicable controls, draft pilot agreement/data inventory, threat changes, support and deletion procedures | Developer + owner + adviser | Real-data readiness checklist with owner/evidence for every gap |
| P4 / W3–W4 | Close priority auth/isolation/operations gaps, implement and exercise backup/restore and monitoring | Developer + reviewer | Ready restricted environment; verified restore and access controls |
| P5 / W5–W7, funding dependent | Complete secure CSV preview on an isolated candidate using synthetic files | Developer + reviewer | Enabled-path upload tests pass; independently usable error/preview flow |
| P6 / W8–W10 | Complete exact-batch approval, transactional apply, movement history and conflict recovery | Developer + reviewer | End-to-end import and reversal tests; Decision 0002 import gate passes |
| P7 / W11–W12 | Onboard one authorized merchant in shadow mode, reconcile data and measure value | Operator + developer | Merchant verifies outputs; no unresolved release blocker |
| P8 / end W12 or later | Review measured results and support cost | Owner + merchant + reviewer | Stop, extend or explicitly approve the next small rollout |

The 12-week sequence is a provisional estimate for this restricted inventory
pilot, subject to P3 gap sizing. It excludes the full R1 connector, finance,
customer and automation scope. The commercial plan's 14–18-week R1 estimate
assumes a larger full-time team; it cannot be applied to this student schedule
or interpreted as time already saved by the demo.

At each P checkpoint, provide a short result: changed behavior, evidence,
remaining gaps, cost and next scope. Follow the owner's existing step-by-step
approval preference. Complete local preparation before requesting deployment
approval. No need for repeated approval of already authorized routine checks.

## 4. Preserve the seven-day meeting preparation window

| When | Required action | Evidence |
|---|---|---|
| T-6 | Confirm freeze SHA and current health; classify any blocker | Candidate/config record |
| T-5 | Independent teammate reviews all five answers and language/date labels | Named review with corrections or acceptance |
| T-4 | Walk through recovery instructions and confirm fallback files exist | Operator can locate and use recovery material; no invented restore claim |
| T-3 | Human operator rehearses on actual device and network | Ten-minute walkthrough without developer intervention |
| T-2 | Prepare a paced fallback recording of synthetic data | Reviewer opens the video, checks readability and confirms no credentials appear |
| T-1 | Confirm meeting, account and backup connection | Operator checklist |
| T | Warm services 30 minutes early, demonstrate and record feedback | Merchant feedback and next decision |

Day 14's two automated walkthroughs and three viewport checks are reusable
technical evidence. Their short automated WebM recordings are not evidence of
a narrated ten-minute presentation, every device/browser, independent human
review, or controlled cold-start recovery. Validate a readable fallback for
the meeting; do not record login credentials or distribute browser state/traces.

Use the existing [operator guide](NOVEMBER_DEMO_OPERATOR_GUIDE.md). Do not ask
for another session capture unless a changed authenticated path needs testing
and no valid session is available.

## 5. Compliance and security work register

Here, compliance means traceable adherence to the project's approved scope,
security requirements and applicable merchant agreements. This plan does not
claim legal compliance, an audit certification or blanket OWASP conformance.
The law applicable to the merchant, data and processing regions must be checked
using current official sources and qualified review at P3; no statutory
retention period or cross-border permission is assumed here.

| Control group | Existing evidence to reuse | Required next evidence / release gate |
|---|---|---|
| Scope and data minimization: SEC-DAT-001/002 | Synthetic demo and pseudonymous keys | Merchant permission, purpose/field inventory, processor/region list; inventory fields only for first pilot |
| Identity: SEC-ID-001–004, 005/006/009 where applicable | Auth0, membership and revocation work | Check enabled pilot roles/invites; privileged MFA and sensitive-change reauthentication before those paths are exposed |
| Isolation: SEC-TEN-001–008 | RLS and Phase 1H tests | Two-tenant tests for each new import/preview/job/object/error/download path; no cross-tenant effects |
| Upload: SEC-INP-004–007 | Parser and dormant scanner tests | Private quarantine/scanner, fresh signatures, fail-closed outages, bounded streaming/body/rows/time, rate limits, safe output and tenant-scoped cleanup |
| Import integrity: SEC-ACT-001–006 | Deterministic rules and proposal patterns | Exact-batch approval, current authorization, version/conflict checks, transactions, idempotency and immutable movement/reversal audit |
| Privacy operations: SEC-DAT-005–010 | Redacted error tests | Agreed retention, deletion/export and backup expiry; separate protected credentials and isolated measured restore |
| Secrets: SEC-SEC-001–006 | Ignored secrets and session state; CI policy | Named secret owner, limited scopes, separate pilot credentials, rotation/revocation procedure |
| Operations: SEC-OPS-002–008 | Health routes and demo rollback instructions | Named response owner, alert delivery test, tenant-disable/rollback/incident drill; measured recovery objectives |
| AI: SEC-AI-001–010 | Deterministic five-family Copilot | Keep deterministic mode; any model activation requires field/processor approval, hard budget limits and permission/injection tests |
| Delivery: SEC-BLD and SEC-SUP | Existing CI and frozen SHA | Applicable scans/build/tests pass for candidate; review environment settings, migration safety and immutable release evidence |

For each row, maintain: requirement ID, enabled feature, owner, current status,
evidence path/run/commit, remaining action and due checkpoint. Allowed statuses:
`VERIFIED`, `GAP`, `NOT_APPLICABLE_YET`, `DEFERRED_FEATURE_DISABLED`.
An existing implementation or inherited pass is not a verified new path.

Privacy deliverables before real-data onboarding: short pilot agreement,
data ownership and processing instructions, privacy notice/contact, subprocessor
and region inventory, retention/deletion/export process, support access rules,
incident responsibilities and end-of-pilot data disposal. Obtain qualified
review for applicable contractual/legal requirements; do not assert that the
merchant's consent alone satisfies them.

Use the existing security contract's exception process for eligible noncritical
gaps: risk owner, compensating control, tracking item and expiry at most 30 days.
Exposed secrets, cross-tenant access, auth bypass, unauthorized external actions
and reachable unmitigated critical vulnerabilities cannot be waived.

## 6. CSV preview and apply implementation order

1. Confirm the approved CSV schema and merchant source of truth using synthetic
   representative samples. First pilot excludes real customer, order, payment,
   employee and bank data under Decision 0002.
2. Prepare private quarantine/scanner deployment and signature freshness checks.
   Enable no hosted upload when scanning is missing or stale.
3. Exercise clean/malicious test files, malformed CSV, duplicate rows, stale
   versions, excessive size/rows and service timeout. Verify proxy/streaming
   protection, concurrent requests and rate limits rather than only headers.
4. Verify safe rendering with an actually enabled preview, including untrusted
   filenames/cell text and spreadsheet formula protections.
5. Verify tenant/role boundaries for previews, errors, background jobs and
   downloads, plus raw-file retention and purge.
6. Build exact-batch review/apply with fresh permission and source-version
   checks, idempotent transactions, attributable movement records and reversal.
7. Run worker restart, duplicate approval, partial failure and restore tests;
   reconcile the resulting inventory with the source.
8. Complete SEC-INP-005–007 and SEC-ACT-006 evidence and get feature activation
   approval before merchant upload. Preview passing alone does not enable apply.

All development occurs on a separate feature branch with production features
disabled by default. A separate test deployment is needed before enabling
upload without changing the frozen demo. If that resource cannot be supported,
continue local synthetic testing and defer hosted activation.

## 7. Controlled pilot measurement and exit decision

At P2 agree targets with the merchant, then measure them during P7. Suggested
initial acceptance targets, subject to that agreement:

- One merchant completes two supervised inventory import cycles.
- All accepted fixture/import rows reconcile with the agreed source; conflicts
  are explicit and no silent overwrite occurs.
- The merchant performs search, attention review and proposal review unaided.
- Record task time before/after, correction rate, support minutes and actual
  infrastructure cost; avoid invented ROI or revenue guarantees.
- No known unauthorized disclosure/write or unresolved blocking finding.
- Deletion/export and recovery requests can be performed by the assigned owner.

Pause intake on a security blocker, wrong stock calculation, unreliable restore
or unaffordable operating cost. Contain the affected feature and preserve
redacted evidence. Expand to 3–5 merchants only after the owner reviews these
results and the commercial pilot gates; one successful merchant is insufficient
evidence of full production readiness.

## 8. What follows later

One connector follows Decision 0002's gate: three interviews, a signed pilot
merchant, representative sanitized data, verified access/scopes and a written
source selection. Do not select Shopify/WooCommerce merely because an adapter
is available. Real finance/customer functionality needs its own approved source
and domain/data controls before leaving synthetic mode.

Preserve the 18 capabilities in the production roadmap. Prioritize the next
capability only when merchant demand, authoritative data, permissions, budget
and review capacity are established. Payments, refunds, purchasing, publishing,
bulk messaging and HR require the separate HIGH_RISK gate.

## 9. Immediate next action

Prepare P0/P1 discovery materials: reviewer/operator assignment, meeting/date
record, three-merchant interview template, system/export inventory, success
measure worksheet and budget decision. This is documentation and research work
that can proceed without modifying the frozen services or collecting real
merchant files. P2 then decides whether funded implementation should begin.

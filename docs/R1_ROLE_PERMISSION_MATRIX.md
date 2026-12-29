# R1 Role and Permission Matrix

**Status:** Accepted by the Project Owner on 2026-10-08
**Decision record:** [0002-commercial-r1-foundation.md](decisions/0002-commercial-r1-foundation.md)

## 1. Enforcement rules

1. Managed identity authenticates the user; BizPilot memberships and permissions authorize the request.
2. Every request has one verified active tenant. Membership in Tenant A grants nothing in Tenant B.
3. The API, workers, exports, files, caches, AI tools, and approval execution all enforce the same permission identifiers.
4. UI visibility is not a security control.
5. Permissions default to deny. New permissions are granted to no role until reviewed.
6. Role changes and removals take effect for new requests and invalidate incompatible pending approvals.
7. Platform roles and merchant roles cannot be combined in one authority context.

Legend: `✓` allowed, `Own` assigned/created records only, `Scoped` only the role's domain and policy, `—` denied.

## 2. Merchant roles

| Capability / permission | Owner | Admin | Operations | Growth | Finance Viewer | Viewer |
|---|:---:|:---:|:---:|:---:|:---:|:---:|
| Open workspace and use permitted dashboard | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `workspace.read` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `workspace.update` | ✓ | ✓ | — | — | — | — |
| Transfer ownership / close workspace | ✓ | — | — | — | — | — |
| `members.read` | ✓ | ✓ | — | — | — | — |
| `members.invite` / suspend / remove | ✓ | ✓ | — | — | — | — |
| Assign Owner role | ✓ | — | — | — | — | — |
| Assign non-owner R1 roles | ✓ | ✓ | — | — | — | — |
| `billing.read` | ✓ | — | — | — | — | — |
| `billing.manage` | ✓ | — | — | — | — | — |
| `connections.read` | ✓ | ✓ | Scoped | Scoped | — | — |
| `connections.manage` | ✓ | ✓ | — | — | — | — |
| `products.read` | ✓ | ✓ | ✓ | ✓ | — | ✓ |
| `products.manage` | ✓ | ✓ | ✓ | — | — | — |
| `inventory.read` | ✓ | ✓ | ✓ | ✓ | — | ✓ |
| `inventory.adjust` | ✓ | ✓ | ✓ | — | — | — |
| `inventory.import` | ✓ | ✓ | ✓ | — | — | — |
| `inventory.export` | ✓ | ✓ | ✓ | — | — | — |
| `tasks.read` | ✓ | ✓ | ✓ | Own | — | ✓ |
| `tasks.manage` | ✓ | ✓ | ✓ | Own | — | — |
| `leads.read` | ✓ | ✓ | ✓ | ✓ | — | ✓ |
| `leads.log` (note a call, ask for a change) | ✓ | ✓ | ✓ | ✓ | — | — |
| `leads.manage` (add, import, approve; full phone number) | ✓ | ✓ | — | — | — | — |
| `quotes.approve` (quotations, discounts, make an order) | ✓ | ✓ | — | — | — | — |
| `widget.manage` (website chat settings) | ✓ | ✓ | — | — | — | — |
| `inbox.read`, `inbox.reply` (website chats that need a person) | ✓ | ✓ | ✓ | ✓ | — | — |
| `customers.segment.read` | ✓ | ✓ | — | ✓ | — | — |
| `customers.detail.read` | ✓ | ✓ | — | Scoped | — | — |
| `customers.export` | ✓ | — | — | — | — | — |
| `campaigns.read` | ✓ | ✓ | — | ✓ | — | ✓ |
| `campaigns.draft` | ✓ | ✓ | — | ✓ | — | — |
| Send/publish campaign | Disabled in R1 | Disabled | Disabled | Disabled | Disabled | Disabled |
| `finance.summary.read` | ✓ | ✓ | — | — | ✓ | — |
| `finance.export` | ✓ | — | — | — | ✓ | — |
| Refund/payout/payment action | Disabled in R1 | Disabled | Disabled | Disabled | Disabled | Disabled |
| `approvals.read` | ✓ | ✓ | Scoped | Scoped | — | — |
| Approve internal inventory/task proposal | ✓ | ✓ | Scoped | — | — | — |
| Approve campaign draft | ✓ | ✓ | — | Scoped | — | — |
| Approve external/high-risk action | Disabled in R1 | Disabled | Disabled | Disabled | Disabled | Disabled |
| `audit.read` | ✓ | ✓ | Scoped | Scoped | — | — |
| `audit.export` | ✓ | — | — | — | — | — |
| `copilot.use` | ✓ | ✓ | Scoped | Scoped | Scoped | Read-only |
| AI usage/budget settings | ✓ | ✓ | — | — | — | — |

### Scope rules

- Operations can approve only internal inventory/task proposals that require `inventory.adjust`, `inventory.import`, or `tasks.manage`; it cannot approve its own future high-risk/external action.
- Growth can approve only unsent campaign drafts. Recipient selection or sending is not enabled in R1.
- Finance Viewer receives deterministic summaries and approved exports only. Copilot tool access is limited to the same finance-read permissions.
- Viewer cannot create a proposal or invoke a mutating tool.
- Admin cannot transfer ownership, close the workspace, manage platform billing identity, export all customers, or use future high-risk actions unless a later decision explicitly grants it.

## 2a. Customer accounts (not a role)

A customer of a shop can sign in to the customer area (`/my`). A customer is never a member: they hold no role and none of the permissions above, so every merchant API route refuses them. What they may see comes only from their grants in `customer_links`, checked by SECURITY DEFINER functions on every request. See [CUSTOMER_PORTAL_THREAT_REVIEW.md](security/CUSTOMER_PORTAL_THREAT_REVIEW.md).

| Capability | Customer (signed in) |
|---|:---:|
| Any merchant permission above, any `/api/v1/` merchant route | — |
| See the shops they are linked to | Own |
| See a quotation or bill saved from its link | That one document |
| See their whole history with a shop | Only after the shop's invitation |
| Open, accept a quotation; report a payment | Own, while the shop's link is live |
| Mark a payment as received | — (the shop approves a `record_payment` proposal) |
| Chat with a shop, see their earlier chats | Own, while the shop's chat is on |
| Another customer's records, costs, stock counts, staff | — |

Shop side:

| Capability | Permission |
|---|---|
| See who has portal access to a customer or lead | `leads.read` |
| Invite to the customer portal, cancel an invitation, remove access | `leads.manage` |

## 3. Platform roles

| Capability | Platform Owner | Platform Operator | Support Agent | Security Responder |
|---|:---:|:---:|:---:|:---:|
| Platform configuration and staff roles | ✓ | — | — | — |
| Tenant identity/status/plan metadata | ✓ | ✓ | ✓ | Scoped |
| Aggregate service health and usage | ✓ | ✓ | ✓ | ✓ |
| Connection/job failure metadata | ✓ | ✓ | ✓ | Scoped |
| Merchant business records by default | — | — | — | — |
| View secrets/plain connector tokens | — | — | — | — |
| Tenant data access request | Approve | Request | Request | Emergency request |
| Time-limited approved tenant view | Scoped | Scoped | Scoped | Scoped |
| Mutate merchant business data | — | — | — | — |
| Suspend tenant access | ✓ | Scoped | — | Incident scope |
| Revoke sessions/credentials | ✓ | Scoped | — | ✓ |
| View protected security audit | ✓ | Scoped | — | ✓ |
| Change billing configuration | ✓ | — | — | — |

R1 does not implement silent impersonation. A support session requires tenant, ticket, reason, requested scope, approver, start, expiry, visible merchant-facing audit, and a banner while active. Support actions cannot approve merchant proposals or modify merchant business data.

## 4. Service identities

| Identity | Allowed | Denied |
|---|---|---|
| API runtime | Tenant-scoped application queries through restricted DB role | Schema changes, backup access, RLS bypass |
| Worker runtime | Claimed tenant-scoped jobs and approved connector calls | Arbitrary tenant selection, migrations, support access |
| Migration job | Reviewed schema migrations under deployment lock | Normal web requests, model calls, merchant workflows |
| Connector worker | Decrypt only required connection secret and call its scoped provider | General secret enumeration, browser exposure, model context |
| Backup operator | Encrypted backup/restore workflow | Normal application reads and writes |
| CI test job | Synthetic test data and read-only repository token | Production secrets, production database, deployment unless protected environment approves |

## 5. Approval rules

An approval is valid only when all are true:

- proposal tenant matches active tenant;
- approver currently has the action-specific permission;
- proposal is pending, unexpired, and not revoked;
- normalized payload hash is unchanged;
- relevant source/config/policy version has not invalidated it;
- any required separation-of-duty rule is satisfied;
- idempotency key has not already completed a different execution.

If any condition fails, execution stops and a new proposal is required.

## 6. Required tests before implementation is accepted

- each role receives exactly its allowed API/tool set;
- hidden buttons cannot be invoked directly through the API;
- active-tenant switching changes scope and cannot reuse Tenant A IDs in Tenant B;
- removed/suspended membership loses read, write, export, job, and approval access;
- Operations/Growth scoped approvals and activity (`audit.read`) cannot cross domains: lists contain only actions the role may decide;
- Finance Viewer cannot reach customer detail, campaign, inventory write, refund, or payment paths;
- Platform Support sees no merchant records without an approved support session;
- support-session expiry and revocation take effect immediately for new requests;
- worker/service identities cannot bypass RLS or claim arbitrary tenants;
- all denied attempts return sanitized errors and create appropriate security telemetry without leaking the target record.

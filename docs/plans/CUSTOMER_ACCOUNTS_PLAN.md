# Customer accounts and the "Access denied" fix: build plan

Status: **done.** Approved by Himel on 2026-12-28. Built phase by phase (not by the Revenue teammate as first planned), each phase on its own branch with CI green, then fast-forwarded to `main` on 2026-12-28 and 2026-12-29. The plan below is kept as written; the outcome and the decisions that changed it come first.

## Outcome (2026-12-29)

| Phase | Branch | Commits on main | What shipped |
|---|---|---|---|
| C0 | `feat/c0-workspace-routing` | 9f4a8d3 | A login with no chosen workspace is sent to `/start` on business pages; `/start` explains the paths; "Access denied" names the role and offers to switch workspace. |
| C1 | `feat/c1-customer-accounts` | d1aedef, 5cd9e4c | Migration 0027: `customer_links`, `customer_invitations`, `widget_sessions.identity_id`, definer functions for shops, view and link. |
| C2 | `feat/c2-customer-area` | 3b5699c | Customer sign-up from the landing page, `/my`, `/my/[shop]`, `/my/join/[token]`, `/api/v1/my/*`. |
| C3 | `feat/c3-customer-linking` | 274364c, 09f7910 | "Save to my account" on `/q` and `/pay`; the owner's "Customer portal" panel (invite, list, cancel, remove); migration 0028: typed-phone matches marked "Phone not verified". |
| C4 | `feat/c4-customer-views` | ae0b9ac, 12d82fb | Migration 0029: open, accept and report payment from `/my`; migration 0030: signed-in chat from `/my/[shop]` with history, the agent's `widget_my_orders` read tool, inbox "Signed-in customer". |
| C5 | `docs/c5-customer-portal-security` | bffe3bc | `docs/security/CUSTOMER_PORTAL_THREAT_REVIEW.md`, role matrix section "Customer accounts (not a role)", README entry. |

Staging database: migrated to **0030_customer_chat** on 2026-12-29.

### Decisions that changed the plan

1. **A quotation or pay link grants that one document only.** The plan had a link connect the customer to the shop's record of them. Because a link can be forwarded, it now grants only the document it opens. The whole history needs the shop's invitation (optionally bound to one email). A forwarded link exposes one document, never past purchases.
2. **Grants name exactly one record:** a customer, a lead, a quotation or an order (`num_nonnulls(...) = 1`). `customer_links` has `quotation_id` and `order_id` besides `customer_id` and `lead_id`.
3. **The signed-in chat moved from C3 to C4, and lives on `/my/[shop]`, not in the embedded widget.** Browsers do not send the BizPilot session cookie into a cross-site iframe, so a signed-in chat inside the shop's website is not possible. C3 did the guest part only: a phone match is marked "Phone not verified".
4. **A chat lead is tied to the shop's customer record only through an invitation.** A customer who holds only a quotation or pay link chats as a new lead of their own, so a forwarded link cannot make a stranger look like that customer.
5. **Customer documents reuse the public link functions.** `bizpilot_customer_document` finds the shop's newest live link for a document the customer's grants cover, and the API passes it to the existing public quotation and pay functions in the same transaction. Accept and payment rules stay in one place; no link reaches the browser; without a live link there is nothing to open.
6. **Role matrix:** a separate section instead of a "Customer" column, because a customer holds none of the staff permissions.

### Next migration

Staging is at **0030**. Never edit 0022–0030; the next change is **0031**.

### Not done (by design)

Phone OTP, orders or a cart from the customer area, shared (Redis) rate limits for several API instances, and a signed-in chat inside the embedded widget. See the threat review's "Deliberately not built".

---


## Context

On staging, signing up always leads to "Create your business". An account without a business sees **"Access denied"** on pages such as Website chat. There is also no way to sign up as a **customer**.

**Cause of "Access denied":**
- `activeWorkspace()` (`apps/web/lib/bff.ts:117`) falls back to the env workspace (`BIZPILOT_WORKSPACE_ID`) when the session has none chosen.
- A login with no membership there gets 401/403 from the API.
- `loadPage()` (`bff.ts:231`) then shows "denied".
- The cause is the same for any login that isn't owner or admin of the staging workspace. It is not a permissions bug: `_OWNER_GRANTS` has every permission, including `widget.manage`.

**Why customers can't simply get a role:** `MerchantRole` (`backend/app/authorization.py:19`) has only staff roles: owner, admin, operations, growth, finance_viewer, viewer. Even viewer can read inventory and leads. Customers must therefore be a **separate kind of principal, never a membership**.

**User decisions (2026-12-28):**
- Scope: the fix plus customer sign-up and login. No shop, cart or online ordering yet.
- Builder: **the friend**. This plan lives on `plan-himel-document`.
- Login: email/Google through the existing Auth0. No phone OTP.
- Each shop is separate, not a marketplace. One customer account can link to several shops. Each shop sees only its own customers.

**Rules for the friend:**
- **Staging is now at migration 0026.** Never edit 0022–0026 again. Every change goes in a new migration, starting at **0027**. *(Superseded: staging is at 0030; see Outcome.)*
- Commit as HATECODER, with no AI attribution lines.
- Open one PR per phase, with CI green. Merge only after review.

---

## C0: fix "Access denied" for logins without a business (small, first PR)

- In `activeWorkspace()` and `loadPage()`/`loadInventoryWorkspace()` (`apps/web/lib/bff.ts`): when the session has no chosen workspace, don't fall back silently to the env workspace. Call `GET /api/v1/me/workspaces`, which already exists from Todo 19.
  - **One** membership: use it.
  - **Several**: go to `/start` to choose.
  - **None**: return a new state, `no_workspace`.
- Keep the env workspace only as a *default choice* for logins that are members of it.
- `StateNotice` and the shell: `no_workspace` shows "You're not part of a business yet" with three buttons:
  - **Create your business** (`/start`)
  - **I have an invite link**
  - **I'm a customer** (`/my`, from C2)
- For `denied`, change the text to "Your role in *<workspace>* can't open this page. Ask the owner." Don't blame the page.
- Tests:
  - A no-membership session gets `no_workspace`, not `denied`.
  - A one-membership session auto-selects.
  - Extend `lib/workspaces.test.ts`, and `e2e/unauthenticated-security.spec.ts` where it applies.

**What Himel can do on staging right now:** sign in with the original owner login, the one whose subject was provisioned as owner. Then open `/members` and invite the new login as **admin**.

## C1: data model for customer accounts (migration 0027)

- **Reuse `identities`** (issuer, subject; `0001_tenant_security_foundation.py`) for the login. Don't make a second identity table.
- New table **`customer_links`**:
  - Columns: `tenant_id`, `identity_id`, `customer_id` (nullable), `lead_id` (nullable), `linked_via` (`quote_link` | `pay_link` | `invite` | `chat`), `created_at`, `revoked_at`.
  - Unique on (tenant, identity) while not revoked.
  - Composite tenant FKs, as in `0022_leads.py`.
  - Forced RLS.
  - Runtime gets SELECT/INSERT plus UPDATE on (`revoked_at`) only.
- New table **`customer_invitations`**: same shape as `workspace_invitations` (`0021_workspaces_invites.py`), with token hash only, 7-day expiry, single use, and an optional email binding. It points at a customer or lead, not a role.
- New column `widget_sessions.identity_id` (nullable): set when a logged-in customer chats.
- **Every customer read and write goes through SECURITY DEFINER functions**, following the `bizpilot_public_quotation` / `bizpilot_public_invoice` pattern:
  - `SET search_path = pg_catalog, public`
  - `REVOKE ALL FROM PUBLIC`, with EXECUTE granted to the authenticator only
  - tenant and customer derived from (issuer, subject) and the link, **never taken from the request**

  Functions:
  - `bizpilot_customer_shops(issuer, subject)`: the shops this login is linked to.
  - `bizpilot_customer_view(issuer, subject, tenant_id)`: their quotations, invoices, orders and chats, with only the columns the public pages already show.
  - `bizpilot_customer_link(issuer, subject, kind, token_hash)`: link through a quote link, pay link or invite token.
- A customer never gets a `memberships` row, so `require_tenant_authority` keeps refusing them everywhere on the merchant side.

## C2: customer sign-up and the customer area (`/my`)

- **Landing** (`components/landing/Landing.tsx`, copy in `lib/landing-copy.ts` in en and bn): add a second call to action, **"I'm a customer: sign up"**. It uses the same Auth0 Universal Login with `screen_hint=signup` and `returnTo=/my`.
- **`/my`** gets its own simple layout, not `AppShell`:
  - "Your shops" list. When empty: "Open a quotation, invoice or invite link from a shop to connect it."
  - **Never shows "Create your business".** A person who is both owner and customer sees a "Switch to business" link.
- **Backend:**
  - New `backend/app/customer_api.py`, using `require_identity` (`api_auth.py:73`) and *not* `require_tenant_authority`.
  - Routes under `/api/v1/my/...`, which call only the C1 functions.
  - Rate limits as in `pay_api`.
- **BFF:** `apps/web/app/api/my/**` routes with the same origin check, key pattern and action allowlist as the existing BFF routes. Session handling uses the existing Auth0 v4 + Redis setup, and no token reaches the browser.

## C3: linking a customer to a shop (proof, never a typed phone)

1. **Through a secret link:** a logged-in visitor on `/q/<token>` or `/pay/<token>` sees **"Save to my account"**, which calls `bizpilot_customer_link` with that token. Having the link is the proof.
2. **Through an owner invite:** a new button, **"Invite to customer portal"**, on the customer or lead page (`LeadSheet`, `/customers/[customerKey]`). It needs `leads.manage` and makes a link to share on WhatsApp. BizPilot sends nothing itself.
3. **Through a logged-in chat:** a logged-in customer who starts a chat at a shop creates a **new** lead linked to their account.
   - It must **never** attach to an existing customer by phone.
   - This also fixes the review finding where `bizpilot_widget_capture_lead` linked any visitor to an existing lead by typed phone. For guests, keep the phone match but mark it **"unverified"** in the inbox.
- The owner can **revoke** a link. Afterwards the customer loses that shop on their next request.

## C4: what a customer sees and does

- Per shop:
  - Their **quotations**, which they can accept, reusing `QuotePage`.
  - Their **invoices**, with pay through the existing pay page and TrxID flow.
  - Their **orders**, read-only.
  - Their **chats**.
- **Logged-in chat:**
  - It is the same Sales agent and tools as the website chat (catalog and shop profile only), with history kept beyond 24 h.
  - Add one read tool, "my quotations, invoices and orders". It calls the C1 view function, so the model can only see this customer's own rows in this shop.
  - The number check, the human takeover and the caps work as they do now.
- **Owner side:**
  - A "Portal account" badge on the lead or customer.
  - In the inbox, a chat is marked **verified customer** or **guest (unverified)**.
- **Out of scope here:** shop pages, cart, placing orders, stock holds, phone OTP, marketplace, payment gateway. When orders come, the owner confirms each one, matching today's approval rule.

## C5: security review and tests (each phase carries its own)

- Write a new `docs/security/CUSTOMER_PORTAL_THREAT_REVIEW.md` covering:
  - customer reaching staff endpoints
  - one customer seeing another's data in the same shop
  - cross-shop leaks
  - link-token replay and guessing
  - invite forwarding
  - a revoked link
  - prompt injection in the logged-in chat
  - data minimisation
- Update `docs/R1_ROLE_PERMISSION_MATRIX.md` with a "Customer (not a role)" column.
- Tests, including `backend/tests/integration/test_postgres_rls.py` for the two-tenant cases:
  - A customer token gets 403 on every `/api/v1/` merchant route.
  - Customer A can't read customer B in the same tenant, or anything in another tenant.
  - A used or expired invite is refused.
  - A typed phone never links an account.
  - After revoke, the shop disappears.
  - The chat read tool returns only the caller's rows.
  - A login that is both owner and customer keeps the two areas separate.
- e2e: the landing shows both sign-up buttons. `/my` while signed out redirects to login. `/my` has no "Create your business".

---

## Critical files

- **Web:**
  - `apps/web/lib/bff.ts` (`activeWorkspace`, `loadPage`)
  - `components/StartWorkspace.tsx`
  - `components/landing/Landing.tsx`
  - `lib/landing-copy.ts`
  - new `app/my/**`, `app/api/my/**`
  - `app/q/[token]`, `app/pay/[token]`
  - `components/LeadSheet.tsx`
  - `components/InboxBoard.tsx`
- **Backend:**
  - new `backend/app/customer_api.py`
  - `backend/app/api_auth.py` (reuse `require_identity`)
  - `backend/app/widget.py` / `widget_api.py`
  - `backend/app/quotations.py`, `backend/app/pay_links.py`
  - new migration `0027_customer_accounts.py`
- **Docs:** the new threat review, the role matrix and the README.


## Verification

- **Each phase the friend builds:**
  - CI green: test, frontend, postgres-rls, docker.
  - `npm run browser:security` passes locally.
  - The new migration is applied to staging with the migration-only script, after a backup.
- **On staging:**
  - A new login with no business sees `no_workspace` with three choices, not "Access denied".
  - Customer sign-up lands on `/my`.
  - Opening a quotation link while logged in and pressing "Save to my account" makes the shop appear.
  - The customer sees only their own quotation and invoice.
  - The same login gets 403 on `/dashboard` data.

# Customer Accounts and the Customer Portal: Feature Threat Review

**Date:** 2026-12-29
**Risk class:** HIGH_RISK. People outside the shop sign in and read the shop's records about them.
**Scope:**
- migrations 0027 (customer accounts), 0028 (unverified phone match), 0029 (customer documents), 0030 (customer chat)
- `backend/app/customers.py`, `backend/app/customer_api.py`
- the signed-in sales agent and `widget_my_orders` in `backend/app/widget.py`
- the inbox marks in `backend/app/inbox.py`
- the web customer area: `/my`, `/my/[shopId]`, `/my/[shopId]/q/[key]`, `/my/[shopId]/pay/[key]`, `/my/join/[token]`
- BFF routes `/api/my/**` and `/api/bff/customer-portal/**`
- "Save to my account" on `/q` and `/pay`; the "Customer portal" panel on lead and customer pages

## What the feature does

- **Sign-up:** a buyer creates a customer account with the same Auth0 sign-in as staff. It lands on `/my`, never on "Create your business".
- **Grants:** a customer is a login (`identities`) with grants in `customer_links`, and never a membership. Each grant names exactly one record:
  - a **quotation**, from "Save to my account" on its link;
  - an **order (bill)**, from "Save to my account" on its pay link;
  - a **customer or lead**, from the shop's invitation (whole history);
  - a **lead**, from a signed-in chat.
- **What a customer sees:** per shop, only the quotations and orders their grants cover, with the columns the public quotation and pay pages already show.
- **Documents:** a customer opens a covered quotation or bill from `/my`, accepts the quotation or reports a payment. This works only while the shop has a live link for that document.
- **Chat:** a signed-in customer chats with the shop from `/my/[shopId]`. It is the website chat (same agent, caps, number check and human takeover) plus one read tool for the customer's own orders.
- **Shop side:** members who read leads see who has portal access to a customer or lead. Members who manage leads invite, cancel invitations and remove access. The inbox marks chats as "Signed-in customer" or "Phone not verified".

## Trust boundaries

| Boundary | Control |
|---|---|
| Browser to BFF | Every mutation route checks the origin (`guardedJson`), caps the body, and validates the shape: shop UUID, document key pattern, link token pattern (22 characters), claim fields, chat token and message length. No access token or link token is handed to the browser in the customer area. |
| BFF to API, customer side | `/api/v1/my/**` routes use `require_identity` only (a verified bearer token) and never resolve a membership. Linking also needs the verified email from `/userinfo`, read with the caller's own token. |
| BFF to API, shop side | `/api/v1/customer-portal/**` routes use `require_tenant_authority`: `leads.read` to list, `leads.manage` to invite, cancel or remove. |
| API to PostgreSQL, customer side | Runs as `bizpilot_authenticator` and calls only SECURITY DEFINER functions with `SET search_path = pg_catalog, public`, EXECUTE revoked from PUBLIC and granted to the authenticator only: `bizpilot_customer_shops`, `_view`, `_link`, `_document`, `_chat_start`, `_chat_owns`, `_chats`, and `bizpilot_widget_my_orders`. The caller is derived inside each function from (issuer, subject) and the token's issue time, never taken from the request. |
| API to PostgreSQL, shop side | Tenant transaction as `bizpilot_runtime`, forced RLS on `customer_links` and `customer_invitations`. Runtime may SELECT grants and UPDATE only `revoked_at, revoked_by_membership_id`; it cannot INSERT a grant. On invitations it may SELECT, INSERT and UPDATE `status`. On `widget_sessions` it reads `phone_matched` and `identity_id`, never the token hash. |

## Threats and mitigations

| # | Threat | Mitigation | Residual risk |
|---|---|---|---|
| C1 | **A customer reaches staff endpoints** | A customer has no membership, so `require_tenant_authority` refuses every merchant route (tested: the resolver denies, routes return 401/403). Customer routes never call the membership resolver (tested: the resolver raises if called). | A login that is both staff and customer keeps both areas, each with its own rules. |
| C2 | **One customer sees another customer of the same shop** | Every read goes through the caller's own live grants. A quotation or pay link grants that one document only. Whole history needs the shop's invitation (tested: Mallory with Alice's forwarded pay link sees only that bill). | A shop that invites the wrong person gives them that customer's history. The optional email binding prevents this when used. |
| C3 | **Cross-shop leaks** | All functions filter on the shop and the caller's grants in that shop. Shop-side queries run under tenant RLS. Another shop's ID returns the same 404 as an unknown one (tested across two tenants). | None known. |
| C4 | **Link token guessing or replay** | Link and invitation tokens are 128-bit and stored only as SHA-256. Linking is limited to 20 tries an hour per login. Revoked or expired links grant nothing. An invitation is single use, expires after 7 days, and is locked while it is accepted. | Limits are per API instance (in memory). |
| C5 | **A forwarded invitation** | With an email bound, only that verified email can accept (`wrong_email`). Without one, the first verified login to accept gets it, which the shop sees in the portal panel and can remove. | Unbound invitations are as safe as the channel they are sent over. The panel says so. |
| C6 | **Access after the shop removes it** | Revoking a grant ends the view, document opening, chat session and chat history on the next request. A forced sign-out (`tokens_valid_after`) ends customer access too (tested). | Pages already open in a browser show stale data until the next request. |
| C7 | **A stranger chats as a known customer by typing their phone** | A signed-in chat always uses the customer's own lead and never matches by phone. A guest chat matched only by a typed phone is marked `phone_matched`. The inbox shows "Phone not verified" and the lead history says "(not verified)". The visitor is not told whether the number was known. | A busy member may still ignore the mark. |
| C8 | **A pay link holder passes as the shop's customer** | A chat lead is tied to the shop's customer record only through the shop's invitation, never through a quotation or pay link (tested). | None known. |
| C9 | **Prompt injection in the signed-in chat** | The same fixed policy runs before any model call. The signed-in agent adds one read tool, and the database decides whose orders it returns: a guest session gets nothing. Every number in a reply must come from a tool result, or the reply is dropped. The agent cannot write, confirm payments or offer discounts. | The model may phrase the shop's record poorly. Figures are still checked. |
| C10 | **Chat session theft or reuse** | The chat token is random, kept in page memory only, and every send or read also checks that the session belongs to this login in this shop and that the login still has a grant. | A script running in the customer's own page could use it. CSP and no inline scripts reduce this. |
| C11 | **Abuse of documents and chat** | Per-login limits: 60 document opens a minute; 10 accepts or payment reports an hour; 10 chat starts an hour; 10 messages and 40 reads a minute. The database keeps its own caps: 3 payment reports per pay link, the shop's daily chat cap, the per-session message cap. A customer gets one chat lead per shop, created under an advisory lock. | Limits are per API instance. |
| C12 | **Payment fraud from the customer area** | A report is the same `bizpilot_submit_payment_claim` as on the pay page. It stays a claim until a member approves a `record_payment` proposal. BizPilot never marks money received on its own. | A false report costs the shop a check, as on the public pay page. |
| C13 | **Cross-site request forgery** | Origin check on every BFF mutation. Public link pages still send no cookies (`credentials: "omit"`); only customer-area pages send the session cookie, same-origin (tested). | None known. |
| C14 | **Link and invitation pages leaking tokens** | `/my/join/[token]`, `/q` and `/pay` are `noindex` and `no-referrer`. In the customer area the shop's link hash stays inside the database transaction and never reaches the browser. | The web host's access log records the token path. |
| C15 | **Shop staff over-reach** | Listing portal access needs `leads.read`; invite, cancel and remove need `leads.manage`. Members cannot create a grant themselves (no runtime INSERT, tested). Inviting, revoking and every customer link are written to `audit_events`. | None known. |

## Data minimisation

- **To the customer:** shop name and contact; per quotation its key, status, validity and total; per order its key, date, status, total, paid and due. Opened documents show only what the shop's own link page shows. The customer never sees customer names, phones, other buyers, costs, stock counts or staff.
- **To the agent:** the same figures, for the signed-in customer only, at most 10 quotations and 10 orders.
- **To the shop:** that a portal account exists, what it covers, and since when. A chat lead's name is the customer's sign-in email, so the shop knows who wrote. The customer's sign-in subject is never shown.

## Deliberately not built

- **Phone OTP and phone-based linking.** A typed phone never proves identity.
- **Orders from the customer area.** No cart, stock holds or placing orders. When added, the shop must confirm each one, as today.
- **Shared rate limits.** Like the other limiters, these live in memory per API instance. Move them to the shared Redis before running several instances.
- **A chat in the embedded widget for signed-in customers.** Browsers do not send the BizPilot session into a cross-site iframe, so the signed-in chat lives on `/my/[shopId]`.

## Setup required

- **Migrations:** 0027 to 0030, applied with the migration-only role. Apply them before deploying the API: the inbox reads the new columns.
- **Links:** `BIZPILOT_PUBLIC_APP_URL` on the API, used for invitation links.
- **Chat:** the signed-in chat needs the shop's website chat switched on. It uses the widget model settings (`BIZPILOT_WIDGET_MODEL`).

## Tests

- **`backend/tests/test_customers.py`:**
  - input and key rules
  - customer routes need a login but never a membership
  - linking outcomes and verified email
  - shop-side permissions (`leads.read` to list, `leads.manage` to change); a customer login refused there
  - document open, accept and payment report, with limits
  - chat start, session ownership and limits
- **`backend/tests/test_widget.py`:** the guest agent keeps its four tools; the signed-in agent adds only `widget_my_orders`; a guest chat cannot read orders; an unsupported figure is dropped.
- **`backend/tests/test_migration_contract.py`:** forced RLS, runtime grants, definer function EXECUTE grants, no DELETE grants.
- **`backend/tests/integration/test_postgres_rls.py`** (PostgreSQL):
  - `test_customer_accounts_see_only_their_grants_and_never_staff_data`: grants, forwarded links, invitations (wrong email, reuse, expiry, cancel), two shops, revoke, forced sign-out, documents through grants and live links only, portal listing
  - `test_a_typed_phone_that_matches_a_lead_is_marked_not_verified`
  - `test_a_signed_in_customer_chats_as_their_own_lead`: grants and switched-off chat, one lead per login, session ownership, history, own orders only, inbox mark, revoke
- **`apps/web/lib/customer-area.test.ts`** and **`e2e/unauthenticated-security.spec.ts`:**
  - customer pages never offer business creation and are `noindex`
  - every customer and portal mutation is refused from another origin
  - public link pages send no cookies; customer-area pages send them same-origin only
  - accessibility checks on `/my` and the invitation page

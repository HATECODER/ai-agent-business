# Invoice Pay Page: Feature Threat Review

**Date:** 2026-12-09
**Risk class:** HIGH_RISK. This is the first endpoint reachable without signing in, and it touches money.
**Scope:** migration 0020, `backend/app/pay_links.py`, `backend/app/pay_api.py`, `apps/web/app/pay/[token]`, `apps/web/app/api/pay/[token]/claim`, `apps/web/components/PayPage.tsx`, and pay links in reminder drafts.

## What the feature does

The shop's payment details are stored as structured fields: bKash number and type, Nagad number, cash on delivery, and a short note.

1. An owner or admin with `finance.record_payment` creates a 30-day link for an invoice. A reminder draft that contains `[pay link]` gets one when it is approved.
2. The customer opens `/pay/<token>` signed out. The page shows the shop's payment numbers, the amount due and the invoice number to use as the reference.
3. The customer pays in their own bKash or Nagad app, then reports the transaction ID (TrxID) and the last 3 digits of the sender number. They can choose cash on delivery instead.
4. The report becomes a pending claim. An owner checks it against their own statement and approves a `record_payment` proposal.

BizPilot never moves money, never calls a payment provider, and never marks an invoice as paid without that approval.

## Trust boundaries

| Boundary | Control |
|---|---|
| Internet to the web pay page and claim route | The token must match the 22-character URL-safe pattern before any API call. The claim route checks `isTrustedMutationOrigin` and validates its body with `parseClaimBody`. The page sends no cookies (`credentials: "omit"`), is `noindex`, and uses `no-referrer`. |
| Web to API, public routes | `POST /api/v1/public/pay/invoice` and `/claim` take the token in the body, not in the URL. They are rate limited per token hash: 30 reads per minute and 5 reports per 10 minutes. |
| API to PostgreSQL | Public routes run only two SECURITY DEFINER functions as `bizpilot_authenticator`: `bizpilot_public_invoice` and `bizpilot_submit_payment_claim`. EXECUTE is revoked from PUBLIC. The runtime role has no INSERT on `payment_claims`. |
| Owner side | Normal sign-in, forced tenant RLS, and permission checks: `finance.summary.read` to view, `finance.record_payment` to create links, save settings and record payments. Recording goes through the proposal and approval flow. |

## Threats and mitigations

| # | Threat | Mitigation | Residual risk |
|---|---|---|---|
| P1 | **Token guessing or enumeration** | 128-bit random tokens (`secrets.token_urlsafe(16)`). Only the SHA-256 is stored (`token_hash`, unique). Links expire after 30 days and can be revoked. Unknown, expired and revoked tokens all return the same "not found". Reads are rate limited. | Negligible guessing probability. |
| P2 | **Token leaks** through history, forwarding, logs or the Referer header | The link shows only shop-level data: no customer name, phone or address. `no-referrer` policy. The token goes to the API in a POST body, so API access logs don't contain it. | The web host's access log records the `/pay/<token>` path. Anyone holding a forwarded link sees the invoice amount and items and can file a claim. A claim records nothing until an owner approves it. |
| P3 | **Cross-tenant disclosure** | The definer functions look up the tenant from the token hash and read only that tenant's order, items, profile and settings. The owner-only `*_definer_read` policies apply only to the function owner. A two-tenant integration test covers isolation and the absence of customer fields. | None known. |
| P4 | **Fake payment claims** (a TrxID that doesn't exist, or a wrong amount) | A claim is only a report, shown as pending. The owner must check the TrxID in their own bKash or Nagad statement before approving. "A model never declares a payment successful" still holds, and so does "BizPilot never records a payment on its own". | The owner may approve without checking. The card asks them to check, and the audit log records who approved. |
| P5 | **Claim spam or flooding** | 3 claims per link (checked in the definer function). Each TrxID is accepted once per shop (unique index). 5 reports per 10 minutes per token. Strict formats: TrxID `^[A-Z0-9]{8,12}$`, last 3 digits `^[0-9]{3}$`, method in bkash, nagad or cod. Claims on fully paid invoices or for disabled methods are refused. | The in-memory limiter is per API instance, so several instances multiply the allowance. The database limits (3 per link, unique TrxID) still hold. |
| P6 | **Phishing look-alike pages** sending customers to a different number | The page lives only on the shop's configured `BIZPILOT_PUBLIC_APP_URL` (https, or localhost in development). Numbers come only from the owner's saved settings and are checked against `^01[3-9][0-9]{8}$`. Changing them needs `finance.record_payment` and is audited. | A copied page on another domain can't be prevented technically. Shops should tell customers to check the domain. |
| P7 | **Injection in shop or customer text** (XSS) | All values render as React text, with no `dangerouslySetInnerHTML` (tested). The pay note is capped at 200 characters with whitespace collapsed. The TrxID is uppercase alphanumeric only. | None known. |
| P8 | **Double recording** of the same payment | `record_payment` from a claim carries `claim_id`. The executor marks the claim recorded in the same transaction and refuses a claim that isn't pending, with a rollback. The unique TrxID index blocks a second report. The amount is capped at what is due when proposed. | An owner could still record the same money manually from another screen. That is an existing owner-error case. |
| P9 | **Cash-on-delivery misuse** | A COD choice is a promise, not a payment. It can't become a `record_payment` proposal (HTTP 409); the owner can only dismiss or note it. | None. |
| P10 | **The pay link becomes a sending channel** | BizPilot never sends messages. **Open in WhatsApp** opens `wa.me/?text=` with no recipient. The owner picks the chat and taps send. | None. |
| P11 | **Misconfiguration** | With no or invalid `BIZPILOT_PUBLIC_APP_URL`, no links are created (409). Reminder drafts get a note instead of a broken link. Without settings, the page shows only "contact the shop". | None. |

## Quotation page (`/q/{token}`, migration 0024)

The customer's quotation page reuses these controls: a 128-bit token stored only as its hash, sent in the request body, 14 days of life, an origin check, no cookies, `noindex`, no referrer and per-token rate limits (30 reads a minute, 5 accepts in 10 minutes). Two definer functions read the quotation and accept it.

- The page shows the shop, products and prices, never the customer's name or phone.
- Anyone holding the link can accept, so Accept only marks the quotation. An owner or admin still approves the order.
- Accepting twice changes nothing. Expired and cancelled quotations cannot be accepted, and cancelling stops the link at once.
- A quotation has at most one working link. Sharing again revokes the earlier one, so a link sent to the wrong number can be replaced without cancelling the quotation.
- Tests: `backend/tests/test_quotations.py` and `test_postgres_rls.py::test_quotations_price_accept_and_convert_once`.

## Honest limits

- **No app deep link.** There is no official deep link that opens the bKash or Nagad app with the amount filled in, so the page shows the number, the amount and the reference with copy buttons and short steps.
- **No automatic verification.** Phase 2 adds automatic verification through a payment gateway: a `PaymentGateway` interface with bKash Tokenized Checkout (create, execute, query) and/or SSLCommerz (session, IPN, validation API). It needs the shop's merchant credentials and its own threat review.
- **Per-instance rate limiter.** The limiter is per process. Before running several API instances, move it to the shared Redis.

## Tests

- `backend/tests/test_pay_links.py`:
  - phone normalisation and settings validation
  - token format and hashing
  - WhatsApp encoding
  - rate limiter
  - route permissions
  - claim to `record_payment` card
  - COD refused with 409
- `backend/tests/test_migration_contract.py`: 0020 grants, RLS, definer functions and EXECUTE revokes.
- `backend/tests/integration/test_postgres_rls.py::test_pay_page_links_claims_and_recording_are_safe_and_isolated` (CI, PostgreSQL):
  - the public read leaks no customer fields or other tenant's data
  - claim limits, duplicates and format checks
  - unknown and expired links (revoked links use the same `revoked_at IS NULL` check)
  - claim approved records the payment exactly once
- `apps/web/lib/pay.test.ts`: claim and settings parsing, token pattern, origin check, no cookies, `noindex`, no-referrer, no raw HTML.

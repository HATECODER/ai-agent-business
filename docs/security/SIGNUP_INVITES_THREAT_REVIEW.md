# Signup, Workspace Switching and Staff Invites: Feature Threat Review

**Date:** 2026-12-09
**Risk class:** HIGH_RISK. This feature creates tenants and memberships, which are the roots of all authorization.
**Scope:**
- migration 0021
- `backend/app/workspaces.py`, `backend/app/workspaces_api.py`, `require_identity` in `backend/app/api_auth.py`
- the web `/start`, `/join/<token>` and `/members` pages
- the session workspace logic in `apps/web/lib/bff.ts`

## What the feature does

- **Signup:** a signed-in person with a verified email creates one business. They become its owner, and the workspace starts empty with one "Main shop" location.
- **Invites:** an owner or admin creates an invitation for an email address and a role. BizPilot shows a one-time link (7 days) to share; it sends no email. The invited person signs in with that email and accepts.
- **Members:** owners and admins change roles and remove members. Each change bumps the member's `permission_version`, which ends their current authority on the next request.
- **Employee link:** a member's login can be linked to an employee record (`people.manage`), so that staff see their own leave and attendance.
- **Workspace switching:** the active workspace is chosen per session and stored in the server-side (Redis) session. The API still checks membership on every request.

## Trust boundaries

| Boundary | Control |
|---|---|
| Browser to BFF | Every mutation route checks the origin (`guardedJson`), caps the body at 4 KB, and validates the shape (UUIDs, roles, token pattern, name rules). |
| BFF to API, no workspace yet | `require_identity` verifies the bearer token (issuer, audience, age), the same as for workspace calls. The verified email comes from the identity provider's `/userinfo` endpoint with the caller's own token, never from the browser or the BFF. |
| API to PostgreSQL, signup and join | Runs through three SECURITY DEFINER functions, as `bizpilot_authenticator` only: `bizpilot_list_workspaces`, `bizpilot_create_workspace`, `bizpilot_accept_invitation`. EXECUTE is revoked from PUBLIC. The runtime role has no INSERT on memberships or tenants and no access to `workspace_signups`. |
| API to PostgreSQL, member changes | The tenant transaction runs as `bizpilot_runtime`, under forced RLS for invitations and tenant-scoped policies on memberships. Column grants allow only `role, status, permission_version, updated_at` on memberships, `status` on invitations, and `membership_id` on employees. |

## Threats and mitigations

| # | Threat | Mitigation | Residual risk |
|---|---|---|---|
| S1 | **Mass workspace creation** (spam, resource abuse) | One workspace per login (`workspace_signups`, primary key = identity). A replayed signup returns the same workspace. Each login gets 10 create or join attempts an hour. A verified email is required. | Many separate verified accounts could each create one workspace. The plan's per-IP limit is not built, because the API only sees the BFF's address. Auth0's own signup protections apply (bot detection where enabled). |
| S2 | **Joining a workspace without being invited** | Joining requires the 128-bit invitation token, which is stored only as its SHA-256. The invitation is single use and expires after 7 days, and the verified email must equal the invited email. Unknown tokens, used, expired and wrong-email invitations are all refused. | A person who controls the invited mailbox and has the link can join. That is the intended design. |
| S3 | **Role escalation** | Only `members.assign_owner` (owners) may invite, promote, demote or remove an owner. Nobody may change or remove their own membership. Admins cannot invite owners (tested). The UI only offers allowed roles, and the API enforces the rules. | The rules are enforced in code, not in SQL. Runtime column grants still stop changes to `tenant_id` and `identity_id`, and stop membership inserts and deletes. |
| S4 | **A removed or demoted member keeps access** | Each change bumps `permission_version`. `bizpilot_has_active_membership` requires an exact version match, so the old authority sees no rows at once. The next request resolves the new role, or is refused for a revoked member (tested). | Pages already loaded in a browser show stale data until the next action. |
| S5 | **Switching into another tenant** | The session stores only the chosen workspace ID and name, written by the BFF after checking `/api/v1/me/workspaces`. Every API call re-resolves membership for that ID. A tampered or stale value gets 403. | None known. |
| S6 | **Unverified or spoofed email** | `/userinfo` must return `email_verified: true`. Emails are lowercased and checked for format and length. Redirects are not followed, and the userinfo URL must use https. | This depends on the identity provider's verification. |
| S7 | **Invitation link leakage** | The `/join` page is `noindex` and `no-referrer`. A leaked link only works for the invited email and only once. Owners can cancel pending invitations. Pending invitations are capped at 20 per workspace. | The web host's access log records the `/join/<token>` path. |
| S8 | **Cross-tenant data in member views** | The members, invitations and employees queries run under tenant RLS, and the two-tenant integration test checks that each workspace sees only its own members. | None known. |
| S9 | **Injection through names and emails** | Business names reject `<`, `>` and control characters on both the web and API sides, and are length-capped in SQL too. Everything renders as React text. | None known. |

## Deliberately not built

- **Demo data for new workspaces.** Loading demo data would need privileged writes across about 20 tables from the runtime role. New workspaces start empty; the demo workspace stays provisioned by `scripts/seed_agent_demo_data.py`.
- **Invitation emails.** BizPilot still sends nothing itself. The owner shares the link, for example through **Open in WhatsApp**.
- **Rate limits across instances.** Like the pay page limiter, the per-login limit lives in memory in each API instance. Move it to the shared Redis before running several instances.

## Setup required

- **Auth0:** enable sign-ups on the database connection. Users must verify their email before they can create or join a workspace.
- **Scope:** the web app now asks for the `email` scope, so existing sessions need to sign in again.
- **Links:** set `BIZPILOT_PUBLIC_APP_URL` on the API, which is also used for invitation links.
- **Userinfo:** `BIZPILOT_OIDC_USERINFO_URL` is optional; it defaults to `<issuer>/userinfo`.

## Tests

- **`backend/tests/test_workspaces.py`:**
  - userinfo verification
  - name and email rules
  - role rules
  - route permissions
  - verified-email requirement
  - rate limit
- **`backend/tests/test_migration_contract.py`:** grants, forced RLS, definer function EXECUTE grants, and no runtime INSERT on memberships.
- **`backend/tests/integration/test_postgres_rls.py::test_signup_invites_and_member_changes_are_safe_and_isolated`** (PostgreSQL):
  - one workspace per login, with replay
  - invitation accept, wrong email, reuse and expiry
  - the old authority stops at once after a role change
  - revoke
  - employee link
  - the runtime cannot forge memberships
- **`apps/web/lib/workspaces.test.ts`** and **`e2e/unauthenticated-security.spec.ts`:**
  - origin checks on every mutation route
  - the session workspace re-checked against membership
  - the `email` scope
  - a `noindex` / no-referrer join page

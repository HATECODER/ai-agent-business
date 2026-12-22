# BizPilot merchant web

This is the commercial Next.js interface. It is separate from the fictional
Streamlit demo at the repository root.

Phase 1F implements the inventory presentation and capability boundary. Phase
1G adds the first managed browser-session/BFF boundary:

- merchant labels instead of database IDs;
- responsive stock table, search, attention filter, status and freshness;
- role-aware import visibility based on server-provided permission names;
- downloadable UTF-8 CSV template and an honest preview-only workflow;
- Auth0 Universal Login with an encrypted HTTP-only, SameSite session cookie;
- encrypted Redis-backed server sessions with issuer-scoped logout indexes;
- server-only access-token forwarding to the FastAPI API;
- one server-configured active workspace, so browser input cannot grant tenant authority;
- live inventory read and same-origin CSV preview forwarding;
- a nonce-based Content Security Policy on application routes;
- a fail-closed screen whenever identity, workspace, or API configuration is absent.

The browser cannot call an access-token endpoint and does not receive or store
the OIDC bearer token. Inventory apply remains unavailable.

Configure the server-only values shown in the repository `.env.example`. For
local development, register `http://localhost:3000/auth/callback` and
`http://localhost:3000` as the Auth0 callback and logout URL. Production must
use exact HTTPS origins. `AUTH0_SECRET` is 32 random bytes encoded as 64 hex
characters. The FastAPI OIDC issuer/audience settings must match the Auth0 API.

```powershell
cd apps/web
npm ci
npm test
npm run typecheck
npm run build
npm run dev
```

Open `http://localhost:3000/` for the public landing page, or `/dashboard`
after signing in. Without a configured session, app pages show the secure
configuration state and disabled actions without synthetic merchant records.

## Design system and UI conventions

**Pages.** Signed-out visitors land on `/` (English or Bangla, `bp_lang`
cookie). Signed-in members start on `/dashboard` (the "Today" view). Every app
page renders inside `components/shell/AppShell.tsx`: sidebar (collapses to a
rail), top bar, phone tab bar, "Ask BizPilot" drawer and the command palette.
Add a page to `components/shell/nav.ts` once; the sidebar, drawer, tab bar and
palette all read it.

**Styles** live in `app/styles/`, imported in this order by `app/layout.tsx`:

| File | Holds |
| --- | --- |
| `tokens.css` | colours (light and dark), type scale, radii, shadows, motion, layout sizes |
| `base.css` | element defaults, focus ring, skip link, keyframes, reduced motion |
| `shell.css` | app shell, sidebar, rail, drawer, top bar, tab bar |
| `components.css` | buttons, notices, panels, metric cards, pills, tables, forms, chat, proposals |
| `pages.css` | page-specific layouts (import, invoices, public pages) |
| `dashboard.css`, `chat.css`, `command.css`, `landing.css` | the dashboard, chat and drawer, approvals and palette, landing page |

Use tokens (`var(--brand)`, `var(--muted)`, `var(--radius)`), never raw colours
in components. Theme (`bp_theme`) and sidebar (`bp_sidebar`) choices are
cookies the server reads, so pages never flash. Preference cookie names must
not contain "session", "auth" or "token" (an e2e test checks storage).

**The CSP shapes the code.** `proxy.ts` sends a nonce-based policy that blocks
inline `style=""` attributes. Size charts with SVG attributes
(`width={…}`, `strokeDasharray`) or CSS classes, not inline styles. Fonts come
from `next/font` and are self-hosted.

**Building blocks** (`components/ui/`): `PageHeader`, `Notice` and
`StateNotice` (signed-out / denied / unavailable), `EmptyState`, `MetricCard`,
`CountUp`, `SortHeader`, `Skeletons`, `PublicFrame`, `useToast()` and
`useUnsavedGuard(dirty)`. Chat pieces are in `components/chat/` and are shared by
the chat pages and the drawer. Agent answers render through `RichText`, a safe
Markdown subset parsed in `lib/richtext.ts` into React text nodes; never use
`dangerouslySetInnerHTML`.

**Rules for screens.** Every number shown comes from an API row (count, sum or
label it, never estimate). Anything that changes data appears as a
`ProposalCard` and waits for approval. Icons come from `lucide-react` with
`aria-hidden="true"` next to visible text. Animations respect
`prefers-reduced-motion`.

**Keyboard.** Ctrl/⌘+K opens the command palette; `g` then a letter jumps
(`g d` dashboard, `g a` approvals, `g c` assistant, `g i` inventory,
`g n` invoices). Esc closes the palette, drawer and menus.

**Checks.** `npm test` (pure helpers in `lib/*.test.ts`), `npm run typecheck`,
and `npm run browser:security`, which builds and runs the unauthenticated
security, landing and axe accessibility (WCAG 2.1 AA, light and dark) specs.

## Phase 1H staging and browser validation

Before testing a staging login, place the required server values in the
repository `.env` or the deployment secret manager, then run:

```powershell
npm run staging:preflight
npm run browser:security
```

The browser security command builds the production application and tests that
build in a real browser. This keeps the CSP assertion aligned with production
instead of the more permissive development policy.

For staging browser checks, set `BIZPILOT_BROWSER_BASE_URL` in the terminal to
the exact HTTPS application origin. Complete Auth0 login yourself and capture
an ignored local browser state:

```powershell
npm run browser:auth:capture
npm run browser:authenticated
npm run browser:demo:rehearse
```

The demo rehearsal runs two isolated Inventory/Copilot walkthroughs plus phone,
tablet and desktop fit checks. It records local fallback videos under
`test-results/`; those authenticated recordings are ignored and must not be
committed or publicly shared. The capture window uses the operator's available
window size. Free Render services can take about a minute to wake, so the BFF
allows 65 seconds for an upstream response before showing an unavailable state.

`playwright/.auth/merchant.json` contains an active session and must never be
committed, shared, uploaded, or retained after the validation window. The
repository ignore policy excludes it. Browser tests use installed Microsoft
Edge locally and pinned Playwright Chromium in CI.

Staging and production also require an authenticated TLS Redis URL in
`BIZPILOT_SESSION_REDIS_URL` and a separate 32-byte hex key in
`BIZPILOT_SESSION_ENCRYPTION_KEY`. Session payloads are AES-256-GCM encrypted
before storage. Session and issuer-scoped `sid`/`sub` index keys are hashed,
and all records have an eight-hour maximum TTL. Configure the Auth0
Back-Channel Logout URI as
`https://<web-host>/auth/backchannel-logout`. A real signed logout event must
invalidate an existing browser session before the revocation gate is accepted.

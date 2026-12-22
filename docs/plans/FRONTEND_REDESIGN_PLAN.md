# BizPilot frontend redesign plan (F1–F6)

23 Dec 2026 · Scope: `apps/web` only. Todo 20–24 (Revenue agents) belong to another teammate.

The goal: a shop owner who opens BizPilot for the first time should trust it within ten seconds. That means the app should feel fast, calm and alive, work as well on a phone as on a laptop, and read naturally in English and বাংলা. All six phases use backend endpoints that already exist. None of them change the API, the database or the security rules.

## Where the frontend stands today

- 18 components and about 1,900 lines of TSX, with one 246-line global `styles.css`. No icon set: the sidebar uses letters ("A", "D", "$").
- After sign-in, `/` redirects to `/agents`. There is no dashboard, no public landing page and no approvals page, although `GET /api/v1/proposals` exists.
- Ten sidebar links sit in one flat list. On a phone they become a horizontal scroll strip.
- Every page loads with a blank screen, then a full render. There are no loading skeletons, transitions, toasts or dark mode.
- The chat shows a complete answer all at once, with no typing feel.
- **Hard constraints that stay:**
  - The strict nonce CSP in `proxy.ts` blocks inline `style=""` attributes and third-party scripts, fonts and images. Dynamic sizes must come from SVG attributes or CSS classes.
  - The BFF security model (origin checks, size caps, server-side session) stays.
  - The existing Playwright security specs must stay green.

## Design direction

| Decision | Choice | Why |
| --- | --- | --- |
| Styling | Plain CSS with design tokens and `@layer`, split into `tokens.css`, `base.css`, `components.css` and `pages.css` | No rewrite of every `className`. Works with the nonce CSP, and adds no build tool. |
| Icons | `lucide-react` (the only new runtime dependency, pinned) | Replaces the letters. Tree-shaken, MIT licence, no network use. |
| Fonts | `next/font/local` with Inter Variable and Hind Siliguri (OFL), both self-hosted | Bangla renders cleanly, and `font-src 'self'` stays. |
| Motion | CSS transitions and keyframes, React `ViewTransition` (Next 16 guide), count-up via `requestAnimationFrame` | No animation library. Every animation respects `prefers-reduced-motion`. |
| Charts | Hand-written SVG sparklines and bars | No library. Sizes come from SVG attributes, so no inline styles are needed. |
| Theme | Light and dark tokens, with the system setting as default and a toggle saved in a cookie | The server reads the cookie, so there is no flash of the wrong theme and no inline script. |
| Brand | Deep green kept as the primary colour, an amber accent for "waiting for you", neutral greys, 8-px spacing grid, 12–16 px radii, soft layered shadows | It keeps BizPilot recognisable, and it looks more modern. |

## F1 — Design system + new app shell

The shell sets the first impression, and every later phase builds on it.

- **Tokens:**
  - colour (surface, elevated, ink, muted, line, brand, success, warning, danger, each in light and dark)
  - type scale (12–44 px, Bangla line-height 1.6)
  - spacing, radii, shadows
  - motion durations (120, 200 and 320 ms)
- **Sidebar:**
  - **Groups:**
    - Overview: Dashboard, Assistant, Approvals
    - AI team: Agents, Drafts, Workflows
    - Business: Inventory, Invoices, Purchases, Appointments
    - Settings: Business profile, Members
  - **Behaviour:** a lucide icon on every link and an animated active indicator. The sidebar collapses to an icon rail, and the choice is remembered.
- **Top bar:**
  - page title and breadcrumb
  - a search box that opens the command palette (built in F4)
  - workspace switcher dropdown (uses `/api/v1/me/workspaces`)
  - theme toggle
  - user menu (profile, switch workspace, sign out)
- **Phone:** a bottom tab bar (Dashboard, Assistant, Approvals, More) and a slide-up sheet for the other pages.
- **Feedback:**
  - `loading.tsx` skeletons for every route
  - one toast system for approve, reject, save and errors (an `aria-live` region)
  - shared `EmptyState`, `ErrorState` and `SignedOutState` components that replace the 8 copies of the denied notice
- **Restyle all existing pages to the tokens:**
  - tables get sticky headers, zebra hover and right-aligned money in tabular numbers
  - cards and forms get focus rings that meet WCAG AA
- **Tests:**
  - typecheck, build and `npm test`
  - Playwright security specs unchanged
  - a new axe-core accessibility smoke check, run locally with Playwright (axe as a dev dependency)

## F2 — Dashboard "Today" (new home after sign-in)

`/` sends signed-in users to `/dashboard`, and sends visitors to the landing page (F5).

- **Data:** the existing endpoints, called in parallel with `Promise.allSettled`, so one failing card never blanks the page:
  - inventory: low or out of stock
  - invoices: unpaid total and count
  - proposals: pending approvals
  - appointments: today
  - drafts: recent
  - workflows: last run
- **Layout:**
  - a greeting with the Dhaka date ("শুভ সকাল, Rahim" style, in the selected language)
  - **4 KPI cards:** Unpaid money, Pending approvals, Low stock items, Today's appointments. Numbers count up, and each card has a 7-point sparkline where the endpoint returns history.
  - **Needs your approval:** the top 3 proposals with inline Approve and Reject, using the existing BFF routes.
  - **Stock alerts list** and **Unpaid invoices list**, each with an "Ask the Assistant" chip that opens the chat with the question filled in
  - **Today timeline:** appointments and workflow results
- **Numbers rule:** every figure comes straight from an API response. The frontend never computes business totals beyond summing rows the API returned, and it labels what it summed.
- **Tests:** a unit test for the loader's partial-failure handling, a role check (a viewer sees no Approve buttons), and the build.

## F3 — Assistant and agent chat that feels alive

- A full-height chat layout with a sticky composer. Enter sends, Shift+Enter adds a new line, and the composer grows as you type.
- **While the model thinks:**
  - a typing indicator ("Inventory Agent is checking stock…") from the routed agent
  - **Typewriter reveal:**
    - the answer text appears word by word
    - it is client-side only and skipped under reduced motion
    - the full text is already received, so no streaming protocol change is needed
- **Safe rich text:**
  - a small renderer for bold, lists, line breaks and ৳ amounts, built as React elements
  - no `dangerouslySetInnerHTML` and no markdown library
- **Source chips** become a collapsible "From your data" row. The routed-agent badge links to that agent.
- **Approval card redesign:**
  - a title, a key/value summary of the payload, and a "what will change" list
  - Approve and Reject buttons with a confirm step for money and stock actions
  - status animates from pending to done
- **Starter prompts** are grouped by agent, and there is an English / বাংলা / Banglish example toggle.
- **Floating "Ask BizPilot" button** on every page opens the Assistant in a side drawer. It reuses the same `AgentChat` and closes with Esc.
- **Agents hub:** cards get icons, a live/drafting badge, a hover lift and a "Try:" prompt that opens the chat already filled in. There is a group filter.
- **Tests:** a unit test of the renderer, including that script tags render as plain text; existing `copilot-security.test.ts` and `agents-security.test.ts` updated; the build.

## F4 — Approvals center + command palette

- **`/approvals` page:**
  - pending, approved and rejected tabs
  - a filter by agent and action type
  - bulk select is left out on purpose: each approval stays a deliberate single click
  - a detail drawer with the full payload and audit info
- **Sidebar badge** with the pending count, refreshed every 60 s while the tab is visible.
- **Command palette (Ctrl/⌘+K):**
  - fuzzy search over pages, agents, recent conversations and actions ("Create pay link", "Run workflows", "Invite member")
  - full keyboard navigation and an accessible combobox pattern
  - no network call except the one that loads recent conversations
- **Keyboard shortcuts:** `g d` dashboard, `g a` assistant, `?` help sheet.
- **Tests:** unit tests for palette filtering and the shortcut map; the approvals loader role check; the build.

## F5 — Public landing page + public pages polish

This is the page a prospective customer sees, so it has to sell honestly.

- **`/` for signed-out visitors:**
  1. **Hero:** "Your shop's AI team — in English and বাংলা". An animated product preview built from real UI components in a static demo state (no screenshots), with primary "Start free" (`/start`) and secondary "Sign in" buttons.
  2. **"AI proposes, you approve":** three animated steps (Ask → Agent drafts → You approve) that show BizPilot never acts alone.
  3. **Agent groups grid:** Growth, Operations, Finance & People, from the real registry names.
  4. **Bangla-first section:** the same question in English, বাংলা and Banglish, with one answer.
  5. **Trust strip:**
     - your data stays in your workspace (row-level security)
     - every change is audited
     - BizPilot never moves money
  6. **FAQ and footer.**
- **Language toggle** EN / বাংলা for the landing page copy, kept in a cookie and served from the server.
- **No fabricated content:** no fake testimonials, customer logos, user counts or pricing. Real ones go in only when the team has them.
- **Restyle the other public pages:**
  - `/start` becomes a step-by-step create-business wizard with progress dots
  - `/join/[token]` and `/pay/[token]` get the new look; they stay noindex and no-referrer
- **SEO:** metadata, Open Graph image (static, self-hosted) and `robots`. The landing page is indexable, and app and token pages stay noindex.
- **Tests:** unauthenticated Playwright adds landing render, CTA links and noindex still on the pay and join pages; build.

## F6 — Polish, performance and accessibility pass

- **Data tables:** client-side sort and filter on Inventory, Invoices and Purchases, sticky first column on phones, and empty states with illustrated icons.
- **Forms:**
  - inline validation messages and a saving state on the button
  - unsaved-changes guard on Business profile
- **Performance:**
  - route-level code splitting checked; the landing page JS bundle stays under 120 KB
  - images through `next/image`
  - fonts subset to Latin and Bengali
- **Accessibility:** axe clean on every page, full keyboard path, colour contrast ≥ 4.5:1 in both themes, and a visible skip link.
- **Visual check:** Playwright screenshots of every page in light, dark and phone width, saved as CI artifacts for review rather than as a pass/fail gate.
- **Docs:** `apps/web/README.md` design-system section (tokens, components, motion rules) so teammates build new pages, such as the Revenue pages, in the same style.

## Working rule

- One phase at a time, F1 → F6. F1 must land first because every later phase uses its tokens and shell.
- **Each phase:**
  - checks: `npm test`, `npm run typecheck`, `npm run build`, the Playwright unauthenticated security spec, and backend tests if any shared file changes
  - a commit as HATECODER and a push to the feature branch `feat/frontend-redesign`
  - a CI poll and a summary with before/after screenshots
  - a wait for the OK before the next phase
- Main is merged only on an explicit OK. Plans and standalone docs go to `plan-himel-document`.

## Open decisions

- [ ] Confirm `lucide-react` as the single new runtime dependency (plus `@axe-core/playwright` as a dev dependency).
- [ ] Product tagline and name of the "Start free" plan, or use "Get started" until pricing exists.
- [ ] Should the app chrome (sidebar labels, buttons) also switch to বাংলা, or only the landing page and agent content? Recommended: the landing page now, and full app i18n later as its own phase.

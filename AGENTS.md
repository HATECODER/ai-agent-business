# Repository Guidance

BizPilot AI is an AI business-agent platform for Bangladeshi SMEs. [PRODUCT_BRIEF.md](PRODUCT_BRIEF.md) gives the long-term vision.

## Where things live

- **Commercial platform (active development):**
  - `backend/app`: FastAPI, PostgreSQL with forced row-level security, Auth0.
  - `apps/web`: Next.js BFF with Redis sessions.
- **Agents:**
  - `backend/app/agents/registry.py`: one `AgentSpec` per agent. An agent is configuration: name, group, instructions, allowed tools, permission.
  - `backend/app/agents/tools.py`: permission-checked tool wrappers.
  - `backend/app/ai/runtime.py`: the single bounded tool-calling loop that every agent shares.
  - `backend/app/actions.py`: the proposal → approve → execute flow.
- **Legacy prototype:** Streamlit + SQLite (`app.py`, `agent.py`, `tools/`, `services/`). Keep it working, but put new features on the commercial platform.

## Rules

- Business numbers come only from deterministic SQL readers (`backend/app/business_facts.py`, `inventory.py`). Never let the LLM calculate money, stock or dates. Tools compute date ranges from the server reference date.
- An agent may only *propose* writes (`propose_task`, `propose_draft`). A member with the matching `approvals.*` permission must approve before anything executes. Execution is idempotent and audited.
- Customers may pay the shop directly from an invoice pay link (bKash, Nagad or cash on delivery); BizPilot never moves money and never marks a payment as received on its own: a customer's report becomes a `record_payment` proposal an owner approves (`backend/app/pay_links.py`).
- No tools for price changes, refunds, payments, transfers, deletes, purchasing, ad spend, external sending or publishing, or hiring decisions. `backend/app/ai/policy.py` refuses these before any model call.
- Every tenant table has `tenant_id`, `FORCE ROW LEVEL SECURITY` and policies in its migration. Runtime grants are the minimum needed. Add a two-tenant test in `backend/tests/integration/`.
- Keep English, Bangla and Banglish working in prompts, UI and eval cases (`backend/app/ai/language.py`).
- To add an agent: add an `AgentSpec`; reuse tools where possible. To add a capability: add a reader and tool (plus a migration if new data is needed) with tests.
- Prefer small, readable functions. Don't add infrastructure (queues, vector DB, new services) until a checkpoint needs it.

## Checks

- Python: `run.ps1 -CheckOnly` on Windows, or `.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp .pytest-tmp`.
- Postgres RLS: set `BIZPILOT_TEST_DATABASE_URL` and run `pytest backend/tests/integration`.
- Web: in `apps/web`, run `npm test` and `npm run typecheck`.
- Update the README when architecture or commands change.
- Never expose API keys or commit `.env` or the SQLite demo database.

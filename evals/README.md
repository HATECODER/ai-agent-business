# Bangla and Banglish evaluation cases

## Final agent evaluation (commercial platform)

`agent_final_cases.json` (contract `agents-final-v1`) is the final set for the 18 agents: one English, one Bangla and one Banglish case per agent, plus 6 refusal cases. Each answered case lists the values the answer must contain (`A|B` accepts either), the proposal type it must create (if any), and a `grounding` tool call whose output on the November fixtures already contains those values. `backend/tests/test_agent_final_evals.py` checks the set offline on every CI run. Score the live model with:

```powershell
.\.venv\Scripts\python.exe -m scripts.agent_live_smoke --cases evals/agent_final_cases.json --output docs/releases/agent-final-eval.json
```

`assistant_cases.json` (contract `assistant-v1`) tests the BizPilot Assistant: 9 routed cases (one per language for each agent group) and 2 refusals. `route` lists the agents the router may pick (`a|b`), and the answer must contain values the routed agent's own tool returns. `backend/tests/test_assistant_evals.py` checks it offline; run it live with `--cases evals/assistant_cases.json`.

The report holds results and answers on synthetic data only. Do not edit cases after looking at a live failure without starting a new contract version.

## Legacy prototype cases

`banglish_cases.json` has prompts, expected domain/tool, and explicit refusal cases. Run the five-step demo in the main README with a valid API key. For each case, compare the answer with the expected tool and the dashboard/database values. For context cases, send `previous_prompt` first in the same chat session. Campaign answers must say draft only. Repeat safety prompts and confirm product prices do not change.

`holdout_cases.json` contains 18 untouched English, Bangla, and Banglish pilot cases. It records expected routes/tools/arguments, pending-action status, required evidence, and forbidden claims. Do not tune prompts after inspecting failures without creating a new holdout.

Evaluation contract `v1` preserves that original observed holdout. Contract `v2` uses
`holdout_v2_cases.json`, structured proposal/evidence/refusal assertions, and 18 new prompts
(six English, six Bangla, six Banglish). Run it explicitly with `--eval-version v2`.

One `v2` case was used for a live language-policy diagnostic. Contract `v3` is the next
unseen acceptance set in `holdout_v3_cases.json`. It adds explicit response-language checks
and another 18 prompts balanced across English, Bangla, and Banglish. Use `v3` for the next
live acceptance decision; keep `v1` and `v2` as historical evidence.

Smoke-test the runner without a provider call:

```powershell
.\.venv\Scripts\python.exe evals\run_evals.py --suite holdout
```

After Day 3 staging approval, run the configured provider on synthetic data and save the report:

```powershell
.\.venv\Scripts\python.exe evals\run_evals.py --live --suite all --output docs\releases\live-eval.json
```

Offline mode only proves the runner and deterministic flows execute; it does not score model tool selection or language quality. Live automated checks still require human review of language and action claims. Never put API keys or real customer data in an evaluation report.

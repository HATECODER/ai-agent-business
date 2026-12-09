# Decision 0012: CSV Import With Strict Validation Instead of Antivirus

Date: 2026-12-09
Status: Accepted by the Product Owner (2026-12-09). Supersedes the staging part of Decision 0011; amends Decision 0007.

## Decision

Inventory CSV import is enabled with `BIZPILOT_IMPORT_MODE=validated`. Uploads pass strict content checks and the existing CSV validator. No antivirus service is needed. An owner or manager approves the import before stock changes.

`BIZPILOT_IMPORT_MODE` has three values:

| Mode | Behaviour |
|---|---|
| `off` (default) | No previews. The endpoints answer 503. |
| `validated` | Content checks + validator. |
| `clamav` | Content checks, then the private ClamAV scan of Decision 0011, then the validator. |

The old `BIZPILOT_IMPORT_PREVIEW_ENABLED=true` still means `clamav`.

## Why antivirus is not required here

Antivirus finds known malicious executables and documents. The import path never gives such a file a way to run:

- The upload stays in memory (5 MB cap), is decoded as UTF-8 text and parsed by Python's `csv` module. It is never written to disk, stored, served back, executed or opened in a spreadsheet by BizPilot.
- Only normalised field values are kept (`inventory_import_rows`), each length-capped and type-checked.

The real risks for this path are below, and each has a control that does not depend on signatures:

| Risk | Control |
|---|---|
| A binary renamed to `.csv` (xlsx, xls, PDF, exe, zip, gzip) | Leading-byte signature check rejects it (`backend/app/import_policy.py`) |
| HTML/JSON/XML disguised as CSV | Rejected when the content starts with `<`, `{` or `[` |
| Control characters, NUL bytes, invalid UTF-8 | Rejected before parsing |
| Oversized input, parser exhaustion | 5 MB, 10,000 rows, 4,096-byte lines, exact headers, per-field length caps |
| Formula injection (OWASP CSV injection) when cells are later exported | Cells starting with `= + - @`, tab or CR are rejected (`validate_inventory_csv`) |
| Abuse of the preview endpoint | 30 previews per workspace per 24 hours (HTTP 429) |
| A stale file overwrites newer stock | Each kept row stores the balance version it saw; apply locks the balances and refuses the whole import if any moved |
| Unreviewed bulk change | Apply is an `apply_inventory_import` proposal; approval needs `inventory.adjust`; one apply per preview (unique constraint) |
| Silent price changes | Import never changes the name or price of an existing item; differences are shown, not applied |

## What apply does

On approval, in one transaction:

1. Re-checks the preview: still live, status `ready` (no errors or conflicts), not applied, digest matches the proposal.
2. Locks the affected balances and checks every row's version.
3. Sets quantity and low-stock threshold on existing balances.
4. Creates products, variants and balances for new SKUs at existing locations. Unknown location codes reject the import; locations are never created.
5. Appends an `inventory_movements` row for each quantity change, with idempotency key `import:{preview}:{row}`.
6. Records the apply.

Database grants follow the same limits:
- The runtime may insert products, variants and balances only as `csv_snapshot` rows with an `import:` reference (row-level security `WITH CHECK`).
- It may update only a balance's `quantity`, `low_stock_threshold`, `record_version` and `updated_at`.
- It has no UPDATE grant on prices or names.

## Residual risk

- **Deviation:** this departs from the "malware scan" wording of SEC-INP-005. A CSV that is valid text cannot carry an executable payload through this path. But if a future feature stores or re-serves raw uploads, or accepts other file types, it must switch to `clamav` mode or add an equivalent scan first.
- **Export:** values are stored as text. Any future CSV/XLSX export must still escape formula-leading cells on output.
- **Text content:** a malicious but well-formed CSV can still contain misleading product names. Owner approval and the preview counts are the control.

## Verification

- `backend/tests/test_import_apply.py` checks signature rejections, the import modes, the request-apply endpoint, the daily limit and payload binding.
- `backend/tests/integration/test_postgres_rls.py::test_csv_import_apply_is_approved_checked_once_and_isolated` checks, on PostgreSQL:
  - the apply itself
  - prices never change
  - a second apply is refused
  - stale stock and unknown locations reject the whole import
  - two-tenant isolation
  - the runtime cannot create catalogue rows outside an import

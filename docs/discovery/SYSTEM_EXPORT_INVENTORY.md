# Merchant system and export comparison

Prepared: 2026-10-14
Status: template; populate only from completed interviews or authorized source documentation

| Interview ID | Merchant vertical | Current source | Source of truth | CSV export | API/webhooks | Update frequency | Key fields available | Known data-quality issue | Access/approval dependency |
|---|---|---|---|---|---|---|---|---|---|
| M-01 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| M-02 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| M-03 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |

## Selection rule

After three interviews, select one narrow first workflow based on common need,
authoritative data access, merchant willingness, privacy risk, support effort
and affordable operation. Shopify, WooCommerce, POS or CSV is not selected by
assumption. Decision 0002 keeps CSV as the current foundation until its market
validation and secure-import gates pass.

## Required comparison output

- Count merchants by source type.
- Rank the top three repeated inventory problems.
- Record the current median task time only if comparable measurements exist.
- Identify one representative sanitized field set; do not store a real export
  in Git.
- Record why the chosen source/workflow wins and why alternatives wait.

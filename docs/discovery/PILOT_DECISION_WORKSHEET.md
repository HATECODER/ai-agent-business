# Restricted pilot decision worksheet

Prepared: 2026-10-14
Checkpoint use: C01 budget/ownership and C03 pilot contract

## C01 owner decisions

| Decision | Current value | Required evidence |
|---|---|---|
| Product Owner | Repository owner | Confirmed in existing acceptance record |
| Developer | Codex + repository owner for credential-only steps | Confirm scope of availability |
| Independent reviewer | Amit Chowdhury, teammate QA reviewer | Availability confirmed 2026-10-14; reviewer must not author the evidence being reviewed |
| Demo operator/support owner | Repository owner | Owner operates the demo and receives pilot support issues |
| November merchant meeting | 2026-11-14, 20:00 Asia/Dhaka | Recommended 60-minute target; confirm attendee availability before sending an invitation |
| Human demo rehearsal | 2026-11-12, 20:00 Asia/Dhaka | Repository owner operates; Amit Chowdhury independently reviews the evidence |
| Extra recurring budget before C04 | BDT 0/month | Free-tier and local-only work; any increase requires a new recorded approval |
| One-time pilot/security budget | BDT 0 | No purchase or paid activation is authorized |
| Developer capacity | 15 focused hours/week | Planning assumption; review actual capacity at each checkpoint |

Zero is a valid current budget decision. It keeps hosted upload, paid scanning
and other funded controls disabled while discovery and local synthetic work
continue.

## C03 pilot contract fields

Complete these only after C02 interviews.

| Field | Decision |
|---|---|
| Named pilot merchant / agreement reference | PENDING |
| Prioritized workflow | PENDING |
| Authoritative source | PENDING |
| Allowed inventory fields | PENDING |
| Explicitly excluded fields | PENDING |
| Roles and permissions | PENDING |
| Two supervised cycles | PENDING |
| Success measures and target values | PENDING |
| Support hours/contact | PENDING |
| Stop conditions | PENDING |
| End-of-pilot export/deletion | PENDING |

## Suggested measures to agree, not assume

- Time to prepare and validate one inventory snapshot.
- Accepted, rejected and conflict-row rates.
- Source-to-BizPilot reconciliation differences.
- Number of corrections made by the merchant.
- Merchant completion without developer intervention.
- Support minutes and actual infrastructure cost per cycle.
- Security/privacy incidents or unauthorized effects: target must be zero.

Targets become acceptance criteria only after the merchant and Product Owner
agree. Do not invent ROI, savings or willingness-to-pay targets retrospectively.

## Resource decision at C04

Obtain current dated quotes before purchase.

| Resource | Required for | Current choice/quote | Approved cap | Decision |
|---|---|---|---|---|
| Web/API/session hosting | Controlled pilot availability | PENDING | PENDING | HOLD |
| PostgreSQL backup/restore | Real-data recovery | PENDING | PENDING | HOLD |
| Private quarantine/scanner | Hosted CSV preview | PENDING | PENDING | HOLD |
| Object storage/retention | Upload/error artifacts | PENDING | PENDING | HOLD |
| Monitoring/alert delivery | Pilot operations | PENDING | PENDING | HOLD |
| Independent security/privacy review | Real-data launch gate | PENDING | PENDING | HOLD |
| Model provider | Only if production model mode is approved | PENDING | PENDING | HOLD |

`HOLD` means the related feature remains disabled; it is not a failed demo.

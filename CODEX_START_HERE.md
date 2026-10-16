# CODEX_START_HERE.md

# Personal Expense Intelligence — Codex Start Here

This repository implements a receipt-first personal financial record application.

## Read this first

Before making architectural changes, read:

1. `DESIGN.md` — product behavior and domain intent.
2. `V1_ENGINEERING_SPEC.md` — concrete V1 implementation contract.
3. `SECURITY.md` — authentication, authorization, tenant isolation, evidence privacy.
4. `DEPLOYMENT.md` — local development, Dell XPS deployment, backups, and cloud migration.
5. `IMPLEMENTATION_PLAN.md` — ordered tickets and acceptance criteria.
6. `AGENTS.md` — repository-wide rules for Codex and other coding agents.

If two documents conflict, do not silently choose one. Preserve the safer/product-consistent interpretation and record the discrepancy as an ADR before changing behavior.

## Development coordination

**Current disposition — 2026-10-16:** sole lead chat
`01a13e4a-fc89-71e0-baa8-2a068e0a84ff` owns design, orchestration and worker
assignments. Chat `01a1430f-f327-7223-8f64-a2395123f552` is the Dell implementation
worker. CONTROL/controller no longer assigns work or approves it. Historical
references to CONTROL, the primary session or deferred PEI-025 work below and in
the PEI-025 design/plan do not override current lead assignments.

Mandatory human keyboard-only and VoiceOver sign-offs are retired. Labels,
keyboard operation, focus, announcements and automated accessibility regressions
remain required. **Human functional acceptance: NOT RUN.** Automated results and
retirement of a sign-off do not establish accessibility certification or ticket
acceptance. Mac R2.1 remains **CLOSED BLOCKED**; do not start Mac runtime work.
Merge, push, deployment and deletion require separate human approval. See
[ADR-0010](docs/adr/0010-pei-025-coordination-and-review-policy.md).

**Historical coordination note, superseded by the disposition above:**

The primary Codex session owns both design and orchestration, per the user's
2026-10-16 decision. A separate CONTROL/controller session is no longer part of
the development process. Historical references to that role do not require a
new controller handoff. Independent design reviews may support the primary
session; the user prefers a high-reasoning model for those reviews.

For frontend appearance, use the
[approved visual direction and mockups](docs/design/2026-10-16-approved-visual-direction.md).
Keep the product, security, engineering, and ticket-order authorities above.

## North-star workflow

The most important V1 flow is:

```text
phone capture/upload
        ↓
EvidenceBundle + EvidenceFiles
        ↓
preprocessing
        ↓
small-model/objective extraction
        ↓
personal context retrieval
        ↓
large-model semantic interpretation
        ↓
deterministic validation
        ↓
TransactionProposal
        ↓
user review/save
        ↓
Transaction + Allocations + Evidence links
```

The common user experience must remain approximately:

```text
take picture
    ↓
looks correct
    ↓
save
```

## Non-negotiable domain rules

- Evidence and transactions are separate.
- A transaction may have multiple allocations/categories.
- Itemization is optional enrichment.
- Unknown/unclassified is valid.
- Receipt totals are authoritative over imperfect item extraction.
- Reimbursements use explicit groups/claims when known.
- Refunds and reimbursements are distinct.
- Reimbursement matching/suggestions are optional.
- Cash is a first-class payment method.
- User corrections become durable personalization data.
- Small models extract facts; large models perform semantic reasoning.
- Application code validates financial math.
- Authentication and ledger-level authorization are V1 requirements.
- Every tenant-owned record must be scoped to a ledger.
- Evidence storage is private.
- Bank integration is future reconciliation, not the product foundation.

## Initial stack

- Frontend: Next.js + React + TypeScript + Tailwind
- Backend: Python 3.12 + FastAPI + Pydantic v2 + SQLAlchemy 2 + Alembic
- Database: PostgreSQL
- Object storage: S3-compatible; MinIO locally/XPS
- Jobs: Redis + RQ
- Auth: external OIDC/JWT provider; V1 default is Supabase Auth
- Tests: pytest, Vitest, Playwright
- Local orchestration: Docker Compose
- Package managers: `pnpm` and `uv`

## Do not begin with AI integration

Build the financial/evidence model and authorization boundaries first. The first implementation order is:

1. repository + containers + CI
2. auth + user/ledger/membership
3. categories/payment methods
4. transactions + allocations
5. evidence storage
6. processing job framework
7. OCR/objective extraction
8. semantic interpretation/proposals
9. personalization
10. reimbursement/refund workflows
11. reporting/search polish
12. optional external reconciliation

See `IMPLEMENTATION_PLAN.md` for concrete tickets.

For every new tenant-owned resource, use the [tenant isolation author guide](docs/testing/tenant-isolation.md)
and supply that resource's own authorization, SQL-scoping and side-effect proofs.
The PEI-014 harness does not count as coverage for future APIs.

For category API changes, read the [PEI-020 category boundary guide](docs/testing/categories.md),
[customizable-defaults ADR](docs/adr/0005-pei-020-customizable-defaults.md), and
[validation evidence](docs/validation/pei-020.md). Category SQL/HTTP isolation,
bounded authorized input and post-commit success are resource-specific proofs.
PEI-020 adds no category frontend or later-ticket work.

For payment-method changes, read the [PEI-021 boundary guide](docs/testing/payment-methods.md)
and [ownership/lifecycle ADR](docs/adr/0006-pei-021-ledger-payment-methods.md).
Payment isolation, optional Cash singleton, commit/cleanup and private-failure
proofs are resource-specific; provisioning and frontend behavior are unchanged.

For browser session/configuration work, read the [frontend session guide](docs/testing/frontend-auth.md)
and approved PEI-015 design/plan. Do not bypass the root coordinator or treat
displayed `/me` memberships as authorization.
Use the guide's separate PostgreSQL regression and explicit browser integration
commands; see [PEI-015 validation](docs/validation/pei-015.md) for the evidence and
outstanding live-provider validation. Do not begin PEI-016+ without authorization.

For transaction persistence, read the [PEI-022 schema guide](docs/testing/transactions.md)
and [ADR-0007](docs/adr/0007-pei-022-transaction-schema.md). Exact typed Decimal writes
and stored NUMERIC/CHAR behavior are distinct boundaries. Same-ledger FK integrity
does not prove membership authorization for future APIs. For PEI-023's internal
allocation primitive, read the caller-owned boundary in the same guide and
[ADR-0008](docs/adr/0008-pei-023-transaction-allocation.md). For the PEI-024 aggregate
API, read [its owner/audit guide](docs/testing/transaction-api.md) and
[ADR-0009](docs/adr/0009-pei-024-transaction-api-audit.md). Audit shares the resource
commit; correlation is never authority. PEI-025+ remains deferred.

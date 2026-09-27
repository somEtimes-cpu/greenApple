# AGENTS.md

# Repository Instructions for Coding Agents

These rules apply repository-wide unless a more specific `AGENTS.md` exists in a subdirectory.

## Required reading

Before the first implementation task in a session, read:
- `CODEX_START_HERE.md`
- the relevant portions of `DESIGN.md`
- `V1_ENGINEERING_SPEC.md`
- `SECURITY.md`
- `DEPLOYMENT.md` when changing infrastructure/deployment
- the current ticket in `IMPLEMENTATION_PLAN.md`

Do not rewrite product decisions merely because another implementation is easier.

## Authority

- `DESIGN.md` is authoritative for product behavior and domain semantics.
- `SECURITY.md` is authoritative for security and privacy constraints.
- `V1_ENGINEERING_SPEC.md` is authoritative for V1 technical implementation.
- `DEPLOYMENT.md` is authoritative for deployment/operations.
- `IMPLEMENTATION_PLAN.md` determines implementation order.

If instructions conflict, do not silently resolve the conflict. Add or propose an ADR.

## Financial correctness

- Use `Decimal`/PostgreSQL `NUMERIC`, never binary floating point, for money.
- Store money amount as a non-negative magnitude; use transaction `direction` for inflow/outflow.
- Allocation sums must equal the transaction amount exactly at the application precision.
- `Unclassified` is a valid allocation.
- Do not drop unmatched money because item extraction is incomplete.
- Do not let an LLM perform authoritative financial arithmetic.
- Do not silently convert transfers into income or spending.
- Refund and reimbursement semantics are distinct.

## Domain model guardrails

Do not simplify away:
- `EvidenceBundle` / `EvidenceFile`
- `TransactionProposal`
- `Transaction`
- `TransactionAllocation`
- optional `TransactionItem`
- `ReimbursementGroup`
- correction/personalization history
- ledger ownership

Do not add a single `category_id` field to `transactions` as the canonical categorization mechanism.

Itemization must never become mandatory for saving a transaction.

## Authentication and authorization

- Never implement custom password storage.
- V1 uses an external identity provider and verifies JWTs server-side.
- Never trust a client-provided user ID or ledger ID as proof of authorization.
- Every tenant-owned query/write must be constrained by the authenticated user's ledger membership.
- Object-storage evidence is private; never create permanent public URLs.
- Add authorization tests for every new tenant-owned resource.
- Cross-ledger access must fail for read, update, delete, and evidence download.
- Do not leak resource existence across unauthorized ledgers when a 404 is safer.

## AI/model rules

- Models return typed structured data.
- Validate every model response with Pydantic and business rules before persistence.
- Preserve raw extraction separately from semantic interpretation.
- Small/specialized models extract objective data.
- The large model performs semantic/contextual reasoning.
- Application code orchestrates model calls.
- Unknown is acceptable; do not fabricate missing facts.
- Explicit user corrections outrank model guesses.
- Do not send an entire financial history to a model when a bounded retrieved context is sufficient.
- Do not place real private receipts in the repository or normal CI fixtures.

## Evidence rules

- Preserve provenance from extracted fields/items to source file/page/region where practical.
- Hash uploaded files.
- Generate an archival derivative and a processing derivative.
- Strip unnecessary EXIF after correcting orientation.
- Do not automatically discard useful color information.
- The large original upload may be deleted only after the archival derivative is verified.
- Multi-image bundles must support ordering, overlap, and user split/merge operations.

## Database rules

- All schema changes require Alembic migrations.
- Prefer foreign keys and database constraints for structural invariants.
- Add `ledger_id` directly to tenant-owned aggregate roots; do not rely on transitive ownership alone for authorization.
- Use UTC timestamps internally and store ledger timezone separately.
- Use soft-delete/void semantics for financial transactions when audit history matters.
- Do not introduce external transaction/bank tables until the corresponding phase unless the schema requires a narrowly scoped placeholder.

## Backend standards

- Python 3.12+
- FastAPI
- Pydantic v2
- SQLAlchemy 2 typed mappings
- Alembic
- `uv`
- Ruff
- mypy or pyright per repository configuration
- pytest

Prefer service functions that require an authorization context rather than unscoped repository calls.

Bad:
```python
get_transaction(transaction_id)
```

Preferred:
```python
get_transaction_for_ledger(
    transaction_id=transaction_id,
    ledger_id=authorized_ledger_id,
)
```

## Frontend standards

- TypeScript strict mode.
- Next.js App Router.
- Do not duplicate backend financial logic in UI.
- Validate API payloads at boundaries.
- Optimize mobile for capture and desktop for analysis.
- Accessibility matters: keyboard support, labels, focus states, semantic controls.
- Do not make low-confidence AI explanations dominate the normal capture flow.

## Testing

Before marking a backend task complete:
- run unit tests,
- run relevant integration tests,
- run lint/type checks.

Before marking a UI flow complete:
- run relevant Playwright flow(s),
- test both mobile and desktop viewport for responsive features.

Every tenant-owned endpoint needs tests for:
- owner/member allowed case,
- unrelated user denied case.

Every financial operation needs edge tests for:
- decimal precision,
- invalid allocation sum,
- zero/partial refund or reimbursement where relevant,
- unknown/unclassified states.

## Migrations and destructive changes

- Never delete or rewrite user financial data as part of a routine migration.
- Migrations must be forward-safe and reviewable.
- If data backfill is necessary, make it explicit and idempotent.

## Secrets

Never commit:
- API keys
- JWT secrets
- database passwords
- object-storage secrets
- real tokens
- private receipt images
- production `.env`

Use `.env.example` for names only.

## Infrastructure

Do not add a new infrastructure service unless it solves a concrete requirement.
Do not introduce Kubernetes for V1.
Do not make public Internet exposure a requirement for local/XPS deployment.
Keep deployment portable through containers.

## Commit/task discipline

For each implementation ticket:
1. state the ticket being implemented,
2. make the smallest coherent change,
3. add tests,
4. run validation,
5. summarize files changed and any ADR-worthy deviation.

Do not combine unrelated architectural rewrites with a feature ticket.

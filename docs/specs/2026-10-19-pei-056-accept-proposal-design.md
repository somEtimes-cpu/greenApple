# PEI-056 — Accept proposal as a confirmed transaction

Tier: FULL. Supervisor D1–D6 authorize implementation; backend and migration only.

## Behavior and trust boundaries
- POST `/api/v1/ledgers/{ledger_id}/proposals/{proposal_id}/accept` requires editor+,
  and a REQUIRED `TransactionCreate` body, exactly the manual-create contract.
- User-reviewed values are authoritative. Never auto-save the stored candidate or
  call `validate_proposal` on user input: that function normalizes model output.
- Reuse manual-create validation, Decimal conversion, allocation balancing,
  category eligibility/ownership, payment ownership, and transaction audit logic.
- First acceptance returns existing `TransactionDetail`, 201; repeat returns 200
  with the same transaction. Repeat bodies must satisfy the wire contract but
  their values are ignored, including allocation totals and reference eligibility.
- No existing response fields change; no frontend contracts or UI are added.
- Missing/foreign proposals and nonmembers return the same 404. Viewers get 403.
  Superseded/rejected acceptance returns fixed 409 `proposal_state_conflict`.
  Invalid/foreign financial references return fixed 422 errors without identifiers.
- Strict bounded JSON parsing follows manual-create transport; private fields and
  raw validation/database exceptions never reach responses. Responses use no-store.

## Atomicity and concurrency
- One short PostgreSQL transaction owns fresh membership validation, row locks,
  transaction/allocations/audit creation, evidence link, proposal accepted timestamp,
  and `review_required → saved` through `transition_bundle`.
- Lock membership, then the proposal's ledger-scoped bundle (when present), then
  the ledger-scoped proposal FOR UPDATE. This matches publication's bundle-before-
  proposal lock order. Re-read proposal state under lock; bound lock/statement time.
- The proposal ID is the idempotency key; simultaneous accepts serialize and the
  second reads current transaction detail through the existing repeatable-read API
  after releasing action locks. An accepted proposal with no transaction
  fails closed with 409. Acceptance during active reprocessing also fails 409;
  no pending proposal or financial writes are lost.
- Reuse the evidence-link path, including its existing audit event. No output
  escapes before commit. Any validation, linking, transition, audit or serialization
  failure rolls back the complete aggregate and leaves the proposal pending.
- Null-bundle proposals can be accepted without evidence for existing schema origins.
- Saved bundles retain the worker/process no-op behavior; processing never accepts.

## Rejection
- POST `.../{proposal_id}/reject`, editor+, empty body, returns existing ProposalView.
- Pending becomes rejected with rejected_at; repeat rejection returns 200 unchanged.
  Accepted or superseded returns fixed 409. No transaction or allocation is created.
- Bundle state remains unchanged, normally review_required: rejection does not undo
  completed extraction or discard evidence. Existing explicit reprocess remains usable.

## Migration and ownership map
- 0014 adds nullable transactions.created_from_proposal_id; existing manual writers
  omit it, existing readers project their unchanged response allowlists.
- Add proposal UNIQUE (ledger_id, id) as the target of the same-ledger composite
  transaction FK, NO ACTION. Partial UNIQUE created_from_proposal_id WHERE NOT NULL
  enforces one transaction per proposal; many manual NULL rows remain valid.
- Use batch_alter_table and portable partial-index predicates for SQLite coverage.
  No backfill, money rewrite, new enum, infrastructure or dependency.
- Apply additive migration before API deployment. Old API/worker remains compatible;
  old instances simply lack these routes. Retain schema on application rollback.
- Explicit downgrade removes only provenance column/index/FK and supporting unique
  constraint, preserving transactions, allocations, evidence and proposals. It loses
  acceptance provenance: verify only in disposable DBs, never routine demo rollback.

## Plan, callers and proof
1. Extract public in-transaction create/link primitives and transaction scope;
   keep manual create/link behavior and existing sensitivity tests intact.
2. Add proposal actions and shared transaction HTTP boundary reuse; update all three
   route inventories, state-machine test, and affected fixture cleanup order.
3. Add migration roundtrip/data-preservation/metadata/FK/uniqueness tests, SQLite too.
4. Test exact four-decimal acceptance, Unclassified, user precedence, invalid sums/
   references, authorization, state conflicts, repeats, two-session races, rollback,
   reject flows, and post-accept worker replay with PostgreSQL and Redis fixtures.
5. Run requested regression suite, Ruff and mypy; independent security/quality review;
   record ≤50-line validation and update only PEI-056's status line.

## Scope and deviations
- Correction history from V1 §18 is deferred to PEI-060 per supervisor; optional item
  persistence, PATCH, frontend/review UI (PEI-055), and real LLM are out of scope.
- ADR-0016 gains only review_required → saved; rejection needs no new state edge.

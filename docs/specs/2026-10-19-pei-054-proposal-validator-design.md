# PEI-054 — Deterministic proposal validator

Tier: FULL. Supervisor decisions D1–D6 govern this ticket.

## Scope and plan
1. Reuse allocation precision and exact summation in a shared pure helper.
2. Add pure `validate_proposal(proposal, *, extraction, refs, today)` returning
   `ValidatedProposal` (an alias of the revalidated `SemanticProposal`).
3. Load authorized active references at publication, normalize before writing,
   and retain provider raw output unchanged. Keep mock as the only provider.
4. Prove arithmetic, tenant isolation, worker failures and idempotency; review
   the diff independently for security, clarity, bounds and affected callers.

## Inputs, trust and output
- `refs` contains active category IDs/scopes, the system Unclassified ID,
  and active payment method IDs/labels. One service helper reads ledger-scoped
  metadata independently of the truncated InterpretationContext.
- Three narrow SELECTs (membership/timezone, categories, payment labels); no
  financial history or per-item queries. Complete active metadata is deliberately
  not capped at model-context limits; test beyond both caps. Publication's
  existing 10s statement timeout applies. Memory scales with ledger metadata.
- Publication retains existing membership locks, role checks and run fencing.
  Read the persisted extraction scoped to ledger/bundle/run; derive `today`
  from an aware UTC instant and the ledger's IANA timezone at publication.
- Structural amount/date/currency validation remains in the strict contracts:
  non-negative NUMERIC(19,4), no floats/rounding, real dates, ISO currency list.
- Always produce a new validated model with `needs_review=True`. Preserve and
  deduplicate review reasons so repeated validation with identical inputs is stable.
- Unknown transaction fields receive their existing missing-field reason.
  No auto-accept, transaction creation or changes to transaction money/direction.

## Allocation normalization
- Unknown/inactive/foreign category IDs become null with `unknown_category`.
  Null and the actual system fallback ID mean Unclassified; canonicalize to null.
- For allocations and items, a known transaction direction permits only that
  direction or `both`. Other scopes become Unclassified with
  `category_direction_mismatch`. Unknown direction preserves active categories;
  PEI-056 revalidates after the user supplies a direction. The trusted system
  fallback ID is always Unclassified and never receives `unknown_category`.
- Duplicate non-fallback category IDs, invalid/zero rows or totals exceeding the
  transaction amount replace the entire set with full Unclassified and
  `allocation_mismatch`. Multiple Unclassified rows are merged, not duplicates.
- Underallocation receives an exact Unclassified remainder and
  `unallocated_remainder`; an equal valid set retains its classified rows.
- Canonical Unclassified has fixed name/rationale and zero confidence.
  Merge it into one row; mark `unclassified` whenever that row exists.
- Unknown amount clears allocations and marks `missing_total`.
  Zero amount uses the existing positive-row/empty-set allocation rule.
- If adding a remainder would exceed the 100-row contract, use full
  Unclassified plus `allocation_mismatch`, preserving the total and reviewability.
- Reuse existing Decimal precision validation, context-independent summation
  and equality check; never use binary floating point or model arithmetic.

## Review cross-checks
- Known proposal amount/currency differing from extracted total produces
  `amount_differs_from_receipt` / `currency_differs_from_receipt`.
- Sum known extracted item totals against subtotal, else total (ADR-0018).
  Also check proposed item totals when present. Either mismatch produces
  `item_sum_mismatch`; no known item totals means no invented item sum.
- Dates after ledger-local today produce `future_date`; direction/kind conflicts
  use `validate_direction_kind` and produce `direction_kind_conflict`.
- Clear unknown item category IDs with `unknown_category`.
- Clear all reimbursement candidate IDs with `unsupported_reimbursement`.
- Match payment hint and active label by exact NFKC + casefold + collapsed
  whitespace equality. Label is nickname, else network, else type. No fuzzy match.
  Keep original hint; unmatched hints produce `unknown_payment_method`.
  No payment ID field: a hint does not select a method or create authority;
  this is the smaller design and avoids a new persisted/API reference.

## Closed reason codes added
`unknown_category`, `category_direction_mismatch`, `allocation_mismatch`,
`unallocated_remainder`,
`amount_differs_from_receipt`, `currency_differs_from_receipt`,
`item_sum_mismatch`, `future_date`, `direction_kind_conflict`,
`unsupported_reimbursement`, `unknown_payment_method`.
Existing six codes remain valid. No frontend diff: supervisor F2 assigns the
proposal contracts to PEI-055, which will introduce their first consumer.

## Failure, compatibility and verification
- Validation errors follow sanitized `semantic_failed`, rolling back publication
  without superseding an earlier pending proposal. Raw output stays private.
- Validator and reference helper remain importable for PEI-056 to rerun with
  fresh references at acceptance. This snapshot cannot authorize a future save.
- Unit tests: exact/under/over/duplicate/invalid/zero/unknown allocations, merged
  fallback, 4dp/max money, extraction checks, hints, missing fields, idempotency.
- PostgreSQL/worker tests: two ledgers, inactive references, metadata beyond
  context caps, local-day boundary, hostile provider, exception rollback/privacy.
- Run requested backend regressions, Ruff and strict `mypy app tests` from backend.
- No migrations, new dependencies, real LLM, accept/reject/PATCH or data rewrites.
  Rollback code together with its additive reason schema; existing JSON stays.

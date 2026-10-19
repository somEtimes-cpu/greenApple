# ADR-0020: Semantic proposal contract

Status: accepted · 2026-10-19 · PEI-050 · FULL; this ADR is the spec.

## Contract and boundaries
- Add `proposals/semantic_contracts.py` and `proposals/semantic.py`; no persistence, routes, worker
  wiring, vendor SDK, network calls, prompt, UI or database changes.
- Reuse PEI-042's strict `_ExtractionModel`, Decimal parser and confidence type;
  models forbid extras, hide input in errors/repr, and revalidate instances.
  Decimal values and decimal strings are accepted; floats/integers/bools,
  non-finite values and excessive representations are rejected, never rounded.
- Money/quantity are non-negative NUMERIC(19,4)-compatible Decimals; confidence
  is 0..1. Currency uses the existing uppercase, pinned ISO-4217 allowlist.
- `TransactionCandidate` retains §7 fields. Amount, date and currency may be
  null. Direction/kind may also be null so an offline mock need not invent them.
  Any of these unknown fields requires `needs_review=True`; no auto-save.
- `AllocationCandidate.category_id=None` means Unclassified, never lost money.
  Amount/confidence remain required. `rationale_code` is `unclassified` or null.
- `review_reasons` is a closed code list: `missing_total`, `missing_date`,
  `missing_currency`, `missing_direction`, `missing_transaction_kind`,
  `unclassified`. No free-text rationale/review decisions; extend deliberately.
- §7 deviation: replace `items: list[dict]` with typed `ProposedItem`: description,
  optional quantity/unit_price/total_amount/category_id, confidence and typed
  extraction sources. This preserves optional itemization and provenance.
- Bound allocations to 100, items to 500, item sources to 20, reimbursement
  candidate IDs to 100 and review reasons to 20. Labels are 1..255 characters,
  descriptions 1..1024, notes ≤4000; other strings inherit the 512 limit.
- Minimal `InterpretationContext`: today, ledger timezone (IANA, ≤64), ledger
  default currency, ≤500 categories `(id, name)`, ≤100 payment methods
  `(id, label)`. Labels ≤255; PEI-051 retrieves authorized bounded context.
- §8.2 deviation: `extraction` may be null for PEI-057 text-only entry; retain
  async keyword-only `interpret(extraction, context, raw_user_input=None)`.
  Raw user input is bounded to 4000 characters at the wrapper boundary.

## Mock and mandatory wrapper
- Mock is deterministic/offline; copy only extracted total amount and currency
  verbatim, with one equal Unclassified allocation. No arithmetic or text facts.
  Without a total, amount/currency remain null, allocations empty and review
  includes `missing_total`. Date/direction/kind stay unknown; always review.
- Wrapper validates inputs, applies a 60s timeout, requires a SemanticProposal,
  revalidates the instance then dumps/re-parses it, including nested mutations.
  Exceptions/invalid output become only `SemanticError("semantic_failed")`
  raised from None; no provider details, OCR text or amounts logged. Preserve
  task cancellation. `SEMANTIC_PROVIDER` defaults to `mock`; all other values fail.
- ADR-0019: receipt/user text is untrusted data. PEI-053 must use dedicated
  delimited data fields, give the model no tools and run adversarial evaluations.
  The mock's adversarial-text test proves inertness, not real-model safety.

## Later obligations and delivery
- PEI-054 owns allocation-sum equality, Unclassified remainder policy, ledger /
  category / payment-method ownership, direction↔kind rules, and ADR-0018's
  item-sum versus extracted subtotal/total reconciliation with mismatch review.
- PEI-052 owns persistence; PEI-053 owns the real adapter. This contract enforces
  shape/intrinsic constraints only and cannot authorize or confirm transactions.
- Plan: contracts + mock/wrapper; focused boundary/privacy/injection tests;
  Ruff/mypy and OCR/extraction regressions; independent quality/security review.
  Rollback removes the new unused modules/env entry; no schema/data action.

# PEI-060a — Merchant identity and saved items

Approved scope: backend foundation for PEI-061/062; FULL review tier.
ADR-0026 supersedes the global merchant assumption in the V1 schema.
## Ownership and compatibility
- Merchants belong to one ledger; unique `(ledger_id, normalized_name)`.
- One pure normalizer: NFKC, casefold, collapse whitespace, trim; empty → none.
- First trimmed display name is canonical; transaction display truth is unchanged.
- Shared transaction creation (manual/accept) resolves the merchant; PATCH resolves
  only changed names, including null. Derived identity is not a correction field.
- Resolution uses conflict-safe insertion then ledger-scoped selection inside the
  caller transaction. Composite foreign keys fence merchant and item ownership.
- Existing API contracts, frontend, allocations and correction fields stay intact.
## Accepted items
- Only the pending accept branch saves validated server-side candidate items.
- Keep order, description, Decimal quantities/prices/totals, confidence and false
  confirmation; no arithmetic or item-total requirement.
- Resolve active categories in one scoped query; invalid references become null.
- Resolve sources in one query scoped to the proposal ledger and bundle; discard
  invalid sources without dropping their items. Batch inserts bound database IO.
- Preserve bounding boxes as JSON decimal strings, raw text and confidence.
- Current ExtractedItemSource has no page_index; save null, never infer from
  line_index. Do not change the extraction/proposal API shape.
- Acceptance, merchant, items, sources, evidence, audit and corrections commit or
  roll back together; replay bypasses all new writes.

## Migration and operator path
- 0018 follows 0017, adds schema only; existing transaction rows are untouched.
- Deploy schema first; drain old writers before enabling new code or backfill.
- Backfill explicitly selects one ledger or all, locks bounded transaction pages,
  fills only null IDs, commits each page, and prints counts without names.
- Retry safely after partial completion. Rollback retains schema and keeps old
  writers drained/read-only (they cannot maintain identity). Downgrade discards only
  this ticket's enrichment and requires backup/authorization on real data.

## Proof and sequence
1. Add schema, resolver and normalization tests; wire creation and update.
2. Save accepted items, add HTTP tenancy/atomicity/replay tests and backfill tests.
3. Check populated PostgreSQL/SQLite up/down, lint/format/types, focused and full
   backend suites, then independent correctness/security review; record limits.

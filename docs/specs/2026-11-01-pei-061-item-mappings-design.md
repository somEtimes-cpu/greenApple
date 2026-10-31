# PEI-061 — Explicit merchant item confirmation
FULL tier; scope: schema, acceptance, saved-item editing, review/detail UI and tests.
Authority: DESIGN §16–17, engineering §6.16/6.22/30, SECURITY, ADR-0026.

## Ownership and invariants
- Reuse merchant NFKC/casefold/whitespace normalization for raw descriptions.
- Only listed acceptance items or an explicit item PATCH confirm an item.
- Accept without `items` preserves existing unconfirmed behavior; replay writes nothing.
- Validate unique zero-based candidate orders and active same-ledger categories;
  null means no category. Item categories never constrain allocations.
- Shared confirmation code owns item changes, mapping observations and corrections.
- Detail includes ordered items with IDs and exact decimal strings, nullable amounts.
- PATCH requires editor membership, locks the parent then item, rejects voided parents.
- Confirmation with the same category on an already confirmed item is a no-op.
- No merchant means no mapping; blank normalized descriptors produce no useful key.
- A changed item category emits one transaction_item/category_id correction event.
- All changes share the caller's commit; errors roll back item, mapping and event.

## Learning and concurrency
- Mapping ownership uses ledger/merchant and ledger/category composite foreign keys.
- First observation: observation_count=1, correction_count=0, confidence=0.5000.
- Each effective confirmation increments observations; a changed mapping preference
  also increments corrections and replaces the preference (including null).
- agreeing_observation_count resets to 1 on preference change; otherwise increments.
- Confidence = agreeing / (agreeing + 1), Decimal precision 28, 0.0001 HALF_EVEN.
- Merchant NO KEY UPDATE lock serializes learners, compatible with parent FK locks.
- Bulk scoped mapping load/insert/update bounds queries independently of item count.
- Full TEXT keys + guarded SHA-256 index preserve long items; see ADR-0027.

## UI, migration and proof
- Collapsed Items disclosure below allocations; existing Money/select/control styles.
- Select changes and Mark all as correct set explicit confirmations; send only those.
- Saved-item edits optimistically update, roll back errors and announce status.
- 20261101_0019 follows 20261031_0018; expand schema/CHECK before application rollout.
- No backfill or existing financial-data rewrite; old clients/writers remain compatible.
- Application rollback keeps schema; downgrade must refuse item correction history
  rather than silently delete it. Real-data schema removal requires backup/approval.
- Test acceptance/permissions/atomicity/counts/concurrency, PostgreSQL/SQLite up/down,
  API validation, frontend unit flows and written mobile/desktop Playwright coverage.
- Independent design/security/code review; full backend and frontend static/unit checks.

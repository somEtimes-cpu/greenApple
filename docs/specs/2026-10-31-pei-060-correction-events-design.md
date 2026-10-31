# PEI-060 correction events
Durable ledger-scoped user corrections feed PEI-061..064; no learning or HTTP/UI changes.
Authority: DESIGN §18.4/On Save, engineering spec §6.25/accept/§30, SECURITY.
Use a separate correction table and a small corrections service; audit remains separate.
Alternatives: audit payloads mix responsibilities; asynchronous recording loses atomicity.

## Shape and canonical values
Migration 20261031_0017 follows 20261022_0016, adding only correction_events.
Columns follow §6.25, with required ledger/user FKs, transaction entity CHECK,
and (ledger_id, entity_type, entity_id) index; JSONB on PostgreSQL, JSON on SQLite.
Corrected None is JSON null (SQL column remains NOT NULL); previous None is SQL NULL.
UTC created_at is database-generated. No existing row is backfilled or rewritten.
Fixed fields: occurred_on, merchant_display_name, direction, amount, currency,
payment_method_id, notes, allocations. Kind, source_name and occurred_at are excluded.
Money uses exact Decimal strings at existing application precision: four places for
all supported currencies, including unknown proposal currency; no ISO minor-unit rounding.
Dates are ISO, IDs strings, nullable unknowns remain null. Labels use existing strip;
notes reuse existing newline/strip normalization, without adding normalization rules.
Allocations are one sorted list of category_id/amount objects, mapping the ledger's
system Unclassified ID to null; order and numeric spelling cannot create changes.

## Ownership, writers and readers
Accept: only locked pending → accepted compares the stored validated semantic candidate
with the validated persisted TransactionCreate result; accepted replay records nothing.
Context allowlist: proposal_id, source (evidence or text), semantic_provider,
semantic_model, prompt_version. Bundle-free manual_assist uses text source.
Update: compare locked stored before/after inside the existing resource transaction;
context is source=edit. Void/unvoid are audit lifecycle events, never corrections.
Pure canonical diff returns one change per unequal field; writer requires LedgerAccess
and caller connection. Reads, if needed, are ledger/entity scoped and bounded.
Never log values or copy receipt/OCR/input/model payloads into context.
Existing locks serialize writes; any correction insert failure rolls back the whole write.

## Plan, review and rollout
1. Add failing canonical, acceptance/update, tenancy/rollback and migration tests.
2. Add model/export/migration and service; wire two owners; update affected fixtures.
3. Independent full design/security/code review; Ruff/format/mypy, focused then full tests.
Upgrade before new workers/API; old code tolerates the additive table but emits no events.
Rollback application first; keep table/data. Explicit migration downgrade drops only
correction_events and loses its history; verify up/down/re-up on disposable PG/SQLite.

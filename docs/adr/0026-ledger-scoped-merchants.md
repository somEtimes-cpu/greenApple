# ADR-0026: Ledger-scoped merchants and accepted item enrichment

Status: accepted — user approved 2026-10-31 (PEI-060a).

## Context
V1_ENGINEERING_SPEC §6.6 describes global merchants. Actual V1 merchant names
come from private receipts and typed text, including personal payees. Sharing
those names would violate ledger isolation. PEI-061/062 need merchant IDs and
saved items; acceptance currently discards the candidate items.

## Decision
Merchants have id, required ledger_id, canonical_name, normalized_name and
created_at. Enforce uniqueness on `(ledger_id, normalized_name)` and same-ledger
transaction references with a composite FK. No aliases, type or website yet.
Canonical names preserve the first trimmed display name. Normalize identity by
NFKC → casefold → whitespace collapse/trim. Keep punctuation and emoji; use no
fuzzy matching. Store normalized_name as TEXT because Unicode normalization can
expand a valid 255-character display name. Empty names resolve to no merchant.

Resolve names within each existing transaction write, race-safely using INSERT
ON CONFLICT DO NOTHING followed by a scoped SELECT. Keep display truth and API
responses unchanged. merchant_id is derived and excluded from correction FIELDS.

Save validated proposal items only during pending acceptance, in that same
transaction. Items retain ledger ownership, raw descriptions, Decimal fields,
confidence, order and unconfirmed status. Active same-ledger categories may be
attached; other categories become null. Only files from the proposal's own
ledger/bundle may be sources. Invalid sources are dropped without losing items.
Items do not need to reconcile to the transaction or have sources.
Source page_index remains null while ExtractedItemSource has no page field;
line_index is not a page. JSON bounding-box decimals remain strings, as in the
existing extraction serialization. No response-contract additions are needed.
Omit unused normalized descriptions, product IDs and metadata columns.

## Rollout and consequences
0018 is additive and performs no data migration. Install schema before new code.
An explicit, idempotent, bounded backfill fills only null merchant IDs; it logs
counts, never names. Drain old writers before enabling new code or backfill: an old
writer could rename a transaction while leaving its non-null merchant ID stale,
which this null-only backfill deliberately cannot repair. Schema deployment alone
may overlap old code. Application rollback retains schema and keeps old writers
drained/read-only until new code resumes or an explicit identity repair is approved.
An explicit schema downgrade loses merchant
identity and item enrichment, so real-data downgrade needs separate authorization
and backup. Original transaction amounts, display names and history are preserved.

A later shared global catalogue may be a separate table containing no personal
data. Aliases and user item confirmation belong to later consumers. Merchant names
can remain duplicated across ledgers intentionally; no data crosses tenants.

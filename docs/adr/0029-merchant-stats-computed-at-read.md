# ADR-0029: Compute merchant category statistics at read time

Status: accepted — supervisor-directed PEI-062 revision, 2026-11-01.

## Context
Engineering §6.23 proposes a merchant_category_stats table. The PEI-062 reader
already aggregates source allocations, so the table has no reader. Maintaining it
adds write overhead and can reject valid transactions when its NUMERIC total overflows.
Scores also age without writes, requiring separate freshness handling for a cache.

## Decision
Replace §6.23’s table with a read-time aggregate bounded by one authorized ledger
and merchant, using the existing ix_transactions_ledger_merchant index.
Active transactions and their allocations remain authoritative; exclude transfers
and system Unclassified. Explicit as_of and ledger timezone determine recency.
Return ranked category counts, Decimal amounts, weighted scores and Decimal shares.
Remove the unshipped cache, its write hooks/locks, refresh script and migration 0021.
PEI-062 adds no migration; the Alembic head remains 20261101_0020.

## Consequences
Writes retain their existing behavior and cannot fail from derived cache overflow.
Reads remain fresh without a scheduler or backfill and return category aggregates,
not source history. Work grows with that merchant’s history, not the whole ledger.
A materialized cache may be added only with a measured need and an actual reader,
including an explicit freshness contract. No existing financial data is rewritten.

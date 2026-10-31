# PEI-062 — Merchant category statistics
FULL tier; backend only. Authority: DESIGN §18.3, engineering §30, ADR-0026/27/29.
ADR-0029 replaces engineering §6.23’s proposed table with a read-time aggregate.

## Source and scope
- Confirmed transactions with merchant_id and their allocations are authoritative.
- Exclude transfers and case-insensitive system Unclassified; no allocation = no signal.
- Count each transaction once per category using allocation uniqueness; sum allocation
  magnitudes exactly without FX conversion. This is a behavioral signal, not an FX report.
- Query one ledger/merchant through existing ix_transactions_ledger_merchant and
  allocation indexes; return category aggregates, not transaction history.
- Work grows with one merchant’s history; no constant-time capacity claim is made.

## Freshness and read contract
- Compute the entire profile at read time; no stored cache, write hooks, locks or jobs.
- merchant_category_profile(access, merchant_id, as_of, *, connection) returns
  list[MerchantCategoryProfile]: category_id, transaction_count, allocated_amount,
  weighted_score, share. Caller owns the DB transaction and authorized LedgerAccess.
- Viewer or stronger may read. Foreign/missing merchant IDs both raise MerchantNotFound.
- as_of is an explicit ledger-local date; aware datetimes convert to ledger timezone;
  naive datetimes fail. Reads have no implicit clock and age correctly without writes.
- Calendar-month subtraction clamps month-end: <=3 months = Decimal 1.0,
  >3 through 12 months = 0.5, older = 0.25. Exact edges use the younger bucket;
  future observations use 1.0. Constants live in backend/app/merchants/stats.py.
- Scores and shares use Decimal precision 38, eight places, ROUND_HALF_EVEN;
  independently rounded shares may not sum to one. Rank by score descending, then UUID.
- Counts, amounts and scores come from one source SELECT; no write-side overflow limit
  is imposed on aggregate amounts. Renames, allocation/date/kind edits, void/restore
  and acceptance are visible through ordinary reads without refresh coordination.

## Delivery and proof
- No API, UI, model calls, migration, scheduler or refresh/backfill script is added.
- Restore existing transaction/model/backfill paths; Alembic head stays 20261101_0020.
- Materialization requires measured need and an actual reader (ADR-0029).
- Prove calendar/timezone edges, weights, Decimal sums/shares, exclusions, split
  allocations, tenancy, lifecycle, acceptance replay and concurrent writes.
- Run static checks, focused/full backend tests and independent correctness/security review.

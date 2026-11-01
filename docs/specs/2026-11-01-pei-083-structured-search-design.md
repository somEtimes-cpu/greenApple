# PEI-083 — Structured search (light-plus; FULL query review)

- Extend GET ledger transactions; keep response, status=all default, date/direction/kind,
  occurred_on DESC/id DESC keyset ordering and existing History reflow motion.
- Readers: History/workspace/API, cursor encoder/decoder, direct service tests.
  Writers: existing transactions, allocations, evidence, relations and claims; unchanged.
- Repeat merchant_id/category_id/payment_method_id up to 20 IDs per field, OR within
  each field and AND across fields; scalar UUID callers remain supported. Unknown or
  foreign IDs yield no matches; unauthorized ledger membership still yields 404.
- merchant_q is a 1–255-character substring of transaction merchant_display_name;
  SQLAlchemy icontains(autoescape=True) treats %, _ and escape characters literally.
- amount_min/max use existing nonnegative decimal-string precision, inclusive bounds;
  compare in PostgreSQL NUMERIC, never browser arithmetic or currency conversion.
- has_evidence means an existing support link. reimbursement means expense OR payment
  membership: any/none/group:UUID/status:<group status>, including closed/cancelled.
- refund_linked means a refund_of relation in either direction whose two transactions
  are confirmed, matching existing active relation semantics. Voided history unchanged.
- Use ledger predicates on parents and every EXISTS/join. EXISTS prevents duplicate
  rows from allocations, evidence or group links. All values are bound parameters.
- Cursor scope includes every effective filter; canonicalize ID sets and decimals.
  Keep legacy scope for legacy filters to allow old no-filter/scalar cursors.
- PEI-065 has not landed: add GET /ledgers/{id}/merchants with q (same literal text
  matching), limit 1–20 and UUID cursor; return merchants [{id,display_name}], next_cursor.
  Ledger membership required; query bounded and deterministic; no financial data writes.
- History uses its existing Sheet (mobile bottom sheet/desktop side panel), active chips,
  category/payment multi-pickers, merchant typeahead, MoneyInput, evidence/refund and
  reimbursement controls. URL holds applied filters, not cursor; Clear all resets both.
- URL/query validation keeps raw amount strings, rejects malformed/duplicate scalar
  fields, and cancels stale requests. References stay scoped to the selected ledger.
- No schema change planned. Measure EXPLAIN ANALYZE on synthetic multi-ledger history
  before deciding an index; if needed use revision 20261101_0025 after 20261101_0024.
- Rollout backend first, then frontend; old clients remain compatible. Rollback frontend
  first; no data migration, backfill, deletion or financial write path changes.
- Implement backend query + tests, frontend controls/URL + tests, then independent
  FULL tenancy/injection review and full validation; supervisor runs Playwright/build.

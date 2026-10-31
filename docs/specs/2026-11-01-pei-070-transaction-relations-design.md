# PEI-070 transaction relations (backend, FULL tier)

- Authority: V1 §6.13/6.18, DESIGN §20/21.1, supervisor ticket requirements.
- Add `transaction_relations`; no transaction backfill or financial rewrites.
- Direct ledger FK, two composite transaction FKs, creator FK, unique directed
  type key, self-link/type/positive amount/confidence constraints; NUMERIC money.
- `from` denotes the refund/reversal/duplicate, `to` the original. This is role
  semantics, not a restriction on entry order or editable business dates.
- Relations stay in the transaction feature: typed contracts, service, HTTP.
- Extend the existing transaction audit helper with relation create/delete events;
  audit and link share one commit; no correction events or transaction mutations.
- Writes require editor; reads viewer; real ledger auth precedes input parsing.
- Lock current membership then both transactions in UUID order on writes.
- Under READ COMMITTED, lock before reading existing key/refund sum; competing
  refunds serialize on the original. Sum only active refund links using Decimal.
- Refund: inflow → outflow, equal currency, required positive partial amount,
  amount ≤ refund amount, active total ≤ original amount (`refund_limit_exceeded`).
- Reversal: opposite directions, equal currency, amount equals both full amounts.
- Duplicate: same direction, null amount. Related: optional positive amount.
- Both endpoints must exist in the authorized ledger and be active for create.
- Same normalized key/body returns 200; different amount returns 409; new is 201.
- DELETE through either endpoint returns 204, scoped to ledger and endpoint.
- GET returns both directions with counterpart summary and outflow refund totals;
  UUID cursor, limit 1–100 (default 50), active=true by default; active=false
  includes retained inactive links. Each row carries its active flag.
- Voiding preserves links; either voided endpoint excludes a link from active
  reads and sums. Voided outflow totals are zero with zero refundable remaining.
- Existing PATCH must reject actual amount/currency/direction changes with active
  refund/reversal links, or direction changes with active duplicate links (409);
  unlink first. Other edits remain available. Parent locking serializes with links.
- Existing transaction detail/list shapes stay unchanged; UI belongs to PEI-076.
- Scope: model/export, self-contained migration 0020 from 0018, transaction feature,
  audit helper callers/tests, contract/HTTP/DB/concurrency/migration proofs, status.
- Expand first, deploy all updated writers before enabling relation writes; old
  writers lack the edit guard. App rollback retains schema and disables link writes.
- Explicit downgrade drops only relations (loses links); test on disposable DBs,
  never as routine production rollback. Existing transactions survive up/down.
- Proof: strict wire/unit rules, real JWT tenancy, audit rollback, frozen existing
  contracts, PostgreSQL blocking race, populated PG/SQLite up/down, full backend.
- No new dependency, infrastructure, reimbursement behavior, or ADR deviation.

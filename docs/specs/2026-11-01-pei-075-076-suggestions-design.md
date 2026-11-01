# PEI-075/076 optional transaction suggestions

Scope: deterministic, ledger-scoped suggestions on confirmed, positive inflows;
transfers are excluded. No model calls, capture changes, or automatic links.
Existing relation and reimbursement writers retain all financial authority.

## Readers, writers and bounds
- New transaction suggestions service reads a consistent transaction snapshot.
- Refund pool: latest 200 confirmed same-currency outflows, strictly before the
  inflow, inclusive 120-day boundary; exclude transfers and already-linked pairs.
- Remaining refundable amount subtracts active refund relations with Decimal.
- Refund eligibility requires merchant identity/name or payment-method evidence;
  date and amount alone never qualify. Rank: merchant ID .50, similar name .30
  (exclusive), payment .20, exact amount/item total .10 (exclusive), ≤30 days .05.
- Claims: latest 100 open/submitted/partially-reimbursed groups, same currency;
  use eligible expense total when no submitted target; prefer exact difference
  (.60), payer/name or
  description similarity (.25), after submission (.10), open (.05).
  Require positive remaining difference plus exact amount or payer evidence.
- Add nullable `submitted_at`, set by the existing explicit submit writer;
  historical submission dates stay unknown. No inferred timestamp/backfill.
- Forgotten expenses: latest 20 eligible ungrouped outflows from the refund
  window; each must share merchant (.35) or a non-system category (.25) with an
  eligible expense in an existing non-cancelled claim (latest 200 expenses).
  Search subsets of at most five, return one exact Decimal-sum set (+.10 each).
- Sort deterministically by score, then date/ID. Return ≤3 refunds, ≤3 claims,
  ≤5 forgotten expenses. Bounds intentionally trade recall for predictable work.

## Dismissal and authorization
- GET requires viewer; POST dismiss requires editor and `limit_writes`.
- `suggestion_dismissals`: ledger, source transaction, kind, candidate ID, typed
  nullable transaction/group targets, composite tenant FKs, unique tuple, timestamp.
- Lock current membership and source on writes; validate target in the ledger.
  Idempotent insert and ID-only audit share one commit. No transaction updates.
- Dismissals are ledger-wide; deleting an empty claim cascades its hint memory.
  Already-attached payments are excluded. Accept uses existing endpoints only.

## UI and verification
- Detail-only quiet “Possible match” disclosure, collapsed below score .60;
  top three combined matches, plain reasons, no percentage or modal.
- Refund/claim amounts use MoneyInput; explicit action, dismiss, server refresh,
  keyboard labels, status announcements and scoped cancellation are required.
- Forgotten sets use an inline claim picker and explicit sequential member PUTs;
  confirmed rows survive partial failure and uncertain outcomes require review.
- Prove scoring boundaries, exact sums, tenancy, retry/audit, unchanged full
  transaction details, migration roundtrip, frontend unit and mocked e2e flows.
- Deploy schema before app; old app ignores additions. Roll back app first;
  downgrade only an unused schema (refuse data loss). No contraction/backfill.

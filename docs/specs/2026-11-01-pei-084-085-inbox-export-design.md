# PEI-084 / PEI-085 — inbox and export

Approved scope: supervisor bundle; light-plus delivery, full export security review.
1. Extend the existing ledger-scoped evidence list with optional `state`.
2. Groups: processing = queued/preprocessing/extracting/interpreting;
   review = review_required with a pending proposal; failed = failed; saved = saved.
   All also retains uploaded/ready and review_required without a pending proposal.
3. Add `/evidence/bundles/counts` returning all/processing/review/failed/saved
   in one aggregate query. Keep `/review-count` unchanged: strict clients and its
   existing pending-proposal semantics make extension less compatible.
4. Receipts retains F4 presentation/motion; URL filter, counts and scoped empty text.
   Retry all failed pages sequentially through the existing process API; announce
   progress, stop on 429 or other failure, cancel stale work on ledger/session change.
5. Export lives in a small exports feature using existing authorization, transaction,
   audit and rate-limit infrastructure. No schema or financial-data migration.
6. Viewer+ GET `/exports/transactions`: format csv/json, required inclusive business
   dates, optional include_voided=false; maximum five calendar years.
7. Bound output to 10,000 CSV rows/JSON transactions, 50,000 nested records and
   32 MiB; exceedance returns a neutral 422 asking for a smaller date range.
8. Prepare a repeatable-read snapshot before HTTP publication; private temporary
   spool permits bounded-memory streaming after DB cleanup and successful audit.
   No partial download for known limits; close spool on failure/disconnect.
9. Every query/join is ledger-constrained. Explicit exported fields exclude storage
   keys, model payloads, auth data and audit contents; evidence count counts bundles.
10. CSV repeats transaction columns once per allocation (zero allocation transaction
    has one row with blank category and allocation_amount=0.0000). Sum allocation
    amounts, never repeated parent amounts. Escape cells starting =,+,-,@,TAB,CR.
11. JSON contains transactions with allocations/items/relations/reimbursement
    memberships. Monetary values stay Decimal strings; transfers remain transfers.
12. Export limit: 30/user/hour, fail closed; no-store attachment, no content logging.
    Audit records generation only, not successful delivery or financial contents.
13. Account action uses authenticated fetch to Blob, accessible status, token-free
    filename/object URL. Keep existing auth cancellation and browser transport.
14. Proof: scoped fixtures, caps/precision/voids/injection/headers/rate-limit tests;
    allocation sums reconcile per currency/direction to cash-flow and SQL totals.
15. Frontend units and mocked desktop/mobile Playwright; supervisor runs browsers.
16. Rollout is additive; old clients/routes continue unchanged. Rollback removes new
    UI/routes without touching financial records; no expand/backfill/contract steps.

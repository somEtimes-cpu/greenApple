# PEI-040 — Redis/RQ worker spec and plan

Authority: supervisor D1–D6 in ADR-0015; V1 §17. No OCR, bundle state machine,
process endpoint, cron or dashboards. Reuse backend package and PEI-033 stage.

Invariants: upload durability precedes enqueue; enqueue failure cannot compensate
an upload. Only UUIDs enter the queue. Every reload/write is ledger constrained.
Never delete an original before derivative verification. Retries cannot duplicate
publishing/audit or alter confirmed transactions. Error output contains no private
file names, object keys, URLs, bytes or tokens. Bound queries and retry counts.

Implementation slices:
1. Test worker idempotency, isolation, content failure and transient retry; add
   nullable file failure code/migration and ID-only RQ orchestration/runtime.
2. Replace inline upload hook, update upload/viewer tests, Compose and Makefile.
3. Add pending/failed contracts, cancellable bounded polling and UI/E2E tests.
4. Run focused backend/Redis gates, frontend gates, Compose validation; independent
   security/quality review and fix findings; record proof in validation/pei-040.md.

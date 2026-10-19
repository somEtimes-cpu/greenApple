# ADR-0016: Evidence processing state and retry ownership

Status: accepted — PEI-041 supervisor D1–D6, 2026-10-18.

## Contract and decisions

- **D1:** `app.evidence.state` owns initial status, explicit allowed edges,
  conditional status writes, and the reorder guard. Updates compare ledger,
  bundle, expected status, and processing-run UUID. Membership is read-locked
  and checked at every write; callers own short transactions. Invalid edges
  and losing writers raise typed errors. No enum change or database trigger.
- **D2:** Implement `uploaded → queued → preprocessing → uploaded`,
  `queued/preprocessing → failed`, and `failed → queued`. `uploaded` means
  evidence retained without extraction; when all image derivatives are verified
  and originals retired (or files are PDFs), it is the preprocessed resting
  state. Completion timestamps distinguish a completed run. It does not mean a
  proposal or transaction is ready. All later statuses are declared with no
  reachable edges until PEI-042+ implements their stage. Existing later success
  states (`review_required`, `ready`, `saved`) are preserved as no-ops.
- **D3:** Ledger-scoped editor+ `POST .../bundles/{id}/process` returns `{id,
  status}`: 202 for pending/running work, 200 for completed/no-op work. Upload
  uses this same service after its durable commit. A fresh run UUID is stored
  before enqueue; RQ's unique job ID includes bundle and run IDs. An active run
  reuses its ID, allowing a later request to repair a crash before enqueue.
  A terminal/missing job can be recovered without duplicating active work.
  A running worker's advisory lock returns 202 before another enqueue attempt.
  Queue failure marks only the matching queued run failed; a delayed failure
  cannot overwrite a newer retry. No automatic HTTP replay or new outbox.
- **D4:** Jobs re-resolve an existing editor/owner of the bundle's ledger,
  preferring its creator when still eligible. The stage rechecks that actor's
  membership before each private file operation. Another editor can recover a
  demoted uploader's evidence. Payloads contain only ledger/bundle/run UUIDs,
  never credentials, filenames, object keys, or client-supplied actor authority.
- **D5:** Processing creates neither proposals nor transactions. Concurrent
  `/process` requests share one persisted run and one unique RQ job. Future
  proposal acceptance must use the **proposal ID** as its idempotency key and
  atomically commit transaction/allocations/evidence/accepted state (V1 §17).
  Reprocessing may supersede pending proposals; it must not accept them.
- **D6:** Reorder remains allowed exactly for `uploaded`, `queued`, and
  `preprocessing`. It takes the existing bundle row lock and uses the central
  guard; extraction and later stages remain forbidden.

## Concurrency and recovery

A bundle advisory lock covers a worker attempt, without holding a transaction
over storage/decoder IO. Status claims and completion are short, fenced writes.
Lock contention retries within the existing three-attempt budget. Reconciliation
of terminal queue state also takes this lock, so it cannot replace a live run.
Final bundle outcome is derived from durable file states, not a stale local
failure flag. Failed file codes clear only on an explicit fresh run. Verified
files retain derivatives and remain skipped. PDFs require no raster processing.
Per-file failure writes lock and recheck the bundle's active run before commit;
a lost failure-commit acknowledgement cannot poison a newer retry's files.
A retry from `failed` queues immediately while the old worker releases its lock;
the new worker uses the existing bounded contention retry.

Queue status is evidence of delivery/liveness, never authorization or the source
of the bundle's financial state. Redis failure returns a fixed 503 and preserves
all evidence. A hard-killed job is recoverable once RQ marks it abandoned/failed;
the endpoint does not guess that a currently started job is dead.

## Delivery plan and verification

1. Add nullable run UUID and central state owner; prove table and CAS race.
2. Route upload/jobs/reorder and `/process` through it; prove tenant roles,
   duplicate calls, retry, demotion, stale generations, and job/request races.
3. Add quiet retry/manual-entry actions and bounded polling restart; unit tests
   and desktop/mobile Playwright scenario. Run focused lint/types/tests and an
   independent security/quality review; record results in validation.

## Migration, compatibility, and rollback

Migration `20261018_0011` adds nullable `processing_run_id`; no backfill, data
rewrite, enum change, or new index. Existing rows remain readable by old code.
Apply the additive migration before API/worker. Drain/stop old workers, deploy
API/worker together, then frontend. Drain the legacy queue before switching
producers. Two-ID legacy jobs remain supported (their RQ job ID derives a stable
run UUID across retries); new jobs add only the run UUID. Old worker binaries
must not consume new jobs.
Application rollback retains the column and private evidence. Drain new jobs
before reverting worker binaries. The explicit schema downgrade drops only the
run UUID column; use it in empty/disposable validation, not routine rollback of
active jobs. Transactions, proposals, and financial data are unchanged.

## PEI-056 acceptance extension (2026-10-19)

| From | To | Owner |
| --- | --- | --- |
| review_required | saved | Explicit proposal accept, atomically with transaction/allocations/evidence |

Acceptance uses the proposal ID as its idempotency key and locks bundle before
proposal, matching publication. Rejection leaves the bundle unchanged (normally
review_required), retaining completed extraction and the explicit reprocess path.
Saved remains terminal for processing; workers never create confirmed transactions.

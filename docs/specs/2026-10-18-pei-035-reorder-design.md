# PEI-035 — Multi-image reorder

Scope: one tenant-scoped write and quiet per-file moves in the evidence viewer.
No migrations, dependencies, OCR, queue, split/merge or transaction attachment.

## Decisions and invariants
- D1: reorder before extraction: `uploaded`, `queued`, `preprocessing` only.
  PEI-034 preprocessing changes per-file derivatives, leaves status `uploaded`;
  a fresh upload is reorderable. Other statuses return 409
  `evidence_bundle_not_reorderable`.
- D2: `PUT /api/v1/ledgers/{ledger_id}/evidence/bundles/{bundle_id}/order`,
  editor+; JSON `{ "file_ids": [UUID, ...] }` is a nonempty exact permutation.
  Duplicate, missing and foreign IDs return sanitized 422 `validation_error`.
  Success persists contiguous positions 0..n-1 and returns the GET bundle view.
  GET and write views gain the existing bundle `status` (no private fields).
- D3: one transaction: recheck/lock membership, lock ledger-scoped bundle
  `FOR UPDATE`, validate status and complete file set, then two SQL updates:
  temporary order = new index + max existing order + 1, then final new index.
  Keep uniqueness/nonnegative constraints active. Record `evidence.reordered`
  in the same commit, following existing evidence audits; no content in audit.
- D4: foreign/missing bundle returns indistinguishable 404; viewer returns 403,
  matching PEI-032. All file queries include authorized ledger and bundle.
- Bound JSON at 64 KiB after authorization and file lookup at submitted count+1;
  use existing 5s lock / 10s statement timeouts, no storage/model IO in transaction.
- Existing uploads create a new bundle atomically; its FK prevents child inserts
  racing the bundle lock. Future append writers must take the same bundle lock.
- Reject integer overflow before temporary writes; failures roll back both phases
  and audit. A one-file permutation succeeds without changing its order.

## Frontend
- Reuse Button quiet and InlineNotice. Show moves only for editor+ and allowed
  statuses. Disable earlier/later at ends and all moves during pending write.
  Complete all file pages before enabling moves; every move sends every ID.
- Preserve visible order until server success; failures retain it and show fixed
  error copy. Scope/navigation changes cancel/fence stale completions.
- Stable file keys preserve identity; restore the moved button's keyboard focus
  after success (even when its direction is now at an end), and announce
  `Moved to position N of M` through a polite live region.
- Full-size next/previous continues to use the server-ordered file array.

## Plan and proof
1. Add failing HTTP acceptance tests for roles, exact permutations, status,
   3-file reversal, re-read, no-op and rollback; update exact route inventories.
2. Add contract, service and route; validate against disposable local PostgreSQL.
3. Add frontend contract/client/controller and accessible moves with unit tests
   for ends, pending, failures, focus, announcements and scope cancellation.
4. Extend synthetic Playwright evidence test for three uploads, move, reload and
   persisted viewer order in desktop/mobile projects; execution per HANDOFF.
5. Run backend lint/types/focused evidence and inventory/auth tests; frontend
   typecheck/lint/unit/build; independent security/code review, fix findings.
6. Record results in docs/validation/pei-035.md and update the ticket status.

## Compatibility and rollback
Readers: bundle GET, frontend contracts/controller/view, unit and E2E fixtures.
Writers: new reorder service; uploads/preprocessing retain existing data shape.
Coordinate backend/frontend rollout because the existing client schema is strict.
Rollback removes write/UI and the status projection; persisted orders remain valid
for existing readers. No data conversion, backfill or destructive contraction.

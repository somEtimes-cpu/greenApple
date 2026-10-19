# PEI-052 — Transaction proposal persistence and read API

Status: implementation authorized by supervisor D1–D6, 2026-10-19.
FULL tier; this spec records the scoped extension of ADR-0016/0017/0020.
Supervisor F1/F2 also authorize frontend wire-contract/polling compatibility fixes;
no visual/copy changes or proposal UI. The existing retry action permits reprocessing.

## Outcome and invariants
- Persist validated semantic suggestions separately from confirmed transactions.
- No transaction/allocations are written; acceptance and deterministic financial
  validation remain PEI-054/056. Every V1 proposal requires user review.
- Malformed/timeout semantic results create no proposal and preserve prior pending
  proposals and the independently committed objective extraction.
- Private raw model output never reaches HTTP responses, logs or exception text.
- Membership, ledger, bundle and processing-run fences apply before reads/writes;
  fresh editor membership and a bundle row lock guard publication.

## Schema and migration 0013
- Add transaction_proposals with §6.12 columns, UUID PK, direct ledger FK,
  nullable evidence_bundle_id and document_extraction_id; all FKs NO ACTION.
- Composite (ledger_id, evidence_bundle_id) FK follows 0012's bundle pattern.
  Add UNIQUE (ledger_id, id) to document_extractions as the target of the
  composite (ledger_id, document_extraction_id) FK. Service also verifies that
  the extraction belongs to this bundle and the active processing run.
- CHECK origin in evidence/natural_language/manual_assist; status in
  pending/accepted/rejected/superseded; confidence NULL or 0..1 NUMERIC(5,4).
- accepted_at is present exactly when accepted; rejected_at exactly when rejected.
- normalized_candidate is a JSONB object. Raw JSON and candidate have a fixed
  4 MiB serialized size ceiling; raw may be SQL NULL for future non-model origins.
- Partial UNIQUE evidence_bundle_id WHERE status='pending'; ledger/id lookup
  index plus ledger/extraction index for provenance lookup/FK operations.
- No backfill, transaction-column change or financial data rewrite.

## Semantic boundary and reads
- interpret returns private frozen SemanticResult(raw_output, proposal), mirroring
  ExtractionResult. Provider protocol retains typed SemanticProposal output and
  gains read-only provider/model_name metadata; mock raw is its JSON dump.
- Strictly revalidate returned/nested models, preserve Decimal as JSON strings,
  reject invalid or oversized JSON with SemanticError('semantic_failed').
- Database JSONB/constraint rejection rolls back publication and becomes the same
  fixed SemanticError; provider exception details remain suppressed.
- Revalidate again before persistence and when reading normalized_candidate into
  SemanticProposal; never round money or infer unknown financial facts.
- Store normalized_candidate = proposal.model_dump(mode='json'), provider/model
  metadata, prompt_version=NULL, requires_review=True and status=pending.

## Worker, recovery and concurrency
- Keep extraction in its existing independent transaction. Resume saved same-run
  extraction without storage/OCR. Load only the exact ledger/bundle/run extraction.
- Activate extracting → interpreting → review_required and interpreting → failed.
  review_required is already the existing review state; no new status is required.
- Build context in a clean inactive Session before the write transaction, with
  UTC now and extraction.merchant_raw.value as optional merchant hint.
- Call create_semantic_provider()/interpret outside database transactions.
- In one short transaction lock bundle, recheck membership/run/extraction, supersede
  previous pending, insert new pending, and transition to review_required.
  Concurrent same-run writers reuse the committed result; stale runs cannot write.
- The row lock serializes publication; the partial unique index backs the invariant.
  A lost commit acknowledgement resumes without another proposal/provider call.
- SemanticError records fixed semantic_failed in existing bundle.failure_reason
  through the fenced state machine, logs codes/resource IDs only, and is terminal.
  Existing transient DB retry budget applies; context DB failures join that budget.
- Explicit /process on review_required queues a fresh run; prior pending survives
  until replacement commits. Other completed states keep their existing behavior.
  Recovery treats interpreting as active and cannot mark extracted-only work complete.
- PDF-only/empty bundles retain uploaded completion and do not invoke semantics.

## API and trust boundaries
- GET /api/v1/ledgers/{ledger_id}/proposals/{proposal_id}, viewer+ via existing JWT
  membership dependency; ledger-scoped read. Foreign/missing/non-member is the
  existing identical 404 envelope; successful and error responses use no-store.
- Response allowlist: id, evidence_bundle_id, origin, status, requires_review,
  overall_confidence, created_at, candidate (validated SemanticProposal).
- Bundle detail adds nullable pending_proposal_id through one bounded scoped query.
- Invalid stored candidate fails closed with a fixed error, never validation inputs.
- Receipt text stays inert data; no prompts, tools, real model, edit or accept API.

## Implementation plan and affected readers/writers
1. Add migration/model/exports and prove constraints, rollback and metadata parity.
2. Extend semantic wrapper and callers/tests; add authorized proposal persistence
   and read service, worker stages, recovery and state-machine tests.
3. Add GET route/main registration/route inventory and bundle detail projection;
   update fixture cleanup and changed worker completion assertions.
4. Run focused PostgreSQL/Redis tests and requested regressions, Ruff and mypy;
   self-review the diff for tenant isolation, private output and concurrency.
5. Record ≤50-line validation and update only PEI-052's status line.

## Proof and rollout
- Test migration up/down/up preserving existing evidence/extractions; cross-ledger
  FKs, direct ledger FK, status/origin/confidence/timestamps and pending uniqueness.
- Test four-decimal round trip, reprocess supersession, two-session publication,
  crash resume, stale run/revocation, raw privacy, malformed/timeout failure keeping
  extraction/prior pending, no transactions, owner/editor/viewer and foreign 404s.
- Apply additive migration before deploying API and worker together. Drain old
  workers first: old binaries would stop after extraction. No mixed worker rollout.
- Application rollback keeps new data/table and drains new jobs. Schema downgrade
  drops proposals and their supporting extraction unique constraint; destructive
  rollback only on disposable test DB, never routine rollback of populated data.
- Supervisor upgrades demo separately; do not connect to port 5433 in this ticket.

## Spec deviations
- Nullable document_extraction_id adds precise extraction-run provenance to §6.12.
- ADR-0016/0017 completion now reaches existing review_required for interpreted
  images; explicit review_required reprocessing is enabled as required by D4.
- Raw size uses an explicit 4 MiB ceiling in addition to existing typed bounds.

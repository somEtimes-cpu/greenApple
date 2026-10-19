# R04 — Readable evidence worker pipeline

Scope: behavior-preserving refactor of `backend/app/jobs/evidence.py`; backend only.
Keep the RQ path/signature, retry budget, legacy UUID5 fence, logs and failure codes.
One async orchestration function claims a run, preprocesses files, extracts,
interprets and finishes; a small Outcome enum names stage results.
One exception classifier owns retry eligibility and sanitized failure metadata.
Per-file handling continues independent files; attempt and connection boundaries
retain their distinct logging, cleanup and public error behavior.
Storage closes before interpretation, including when extraction fails.
Every bundle write still uses transition_bundle with the run fence.
Membership checks, file locks, bounded paging and short transactions stay intact.
The orchestrator holds no DB transaction across storage, OCR or semantic awaits.
Retain both extraction probes: storage/OCR awaits separate their snapshots.
The second probe rechecks membership before semantic-provider construction can fail.
No DB guard is proven redundant under the same transaction; remove none.
Retain actor reloads: separate transactions can observe demotion/replacement editors.
Retain final durable-state checks: an advisory lock does not freeze membership.
No schema, API, provider, frontend or IMPLEMENTATION_PLAN.md change; no new ADR.

Plan: characterize existing behavior; refactor stages/policy; run focused tests;
independently review security, state/fences, readability and bounds; run full gates.
Existing behavioral expectations stay unchanged; adapt internal fixture seams only.
Add focused coverage for error/log compatibility, actor refresh and cleanup precedence.
Validate Ruff check/format, mypy app/tests, requested focused tests, then full pytest.
Use only supervisor PostgreSQL :55432 and Redis :56379/15; never the demo database.
Report sandbox `ps` failures separately and leave committing to the supervisor.
Independent review includes 504 baseline/current cases and the revocation/factory race.
Validation includes exact logs, cleanup precedence, actor replacement and retry mutation.
Final gates: focused 215 passed; full 2,789 passed / 32 sandbox ps failures; Ruff/mypy green.

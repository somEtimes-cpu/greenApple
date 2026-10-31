# PEI-058 — Decision-1 shadow evaluation

Status: accepted design; FULL tier; backend only; updated 2026-10-29.

- Existing proposal publication/acceptance remains authoritative and unchanged.
- Enqueue an ID-only RQ job after the evidence/text proposal commit, on the
  existing evidence queue. Catch enqueue failures without changing the caller.
- Worker rechecks the initiating user's ledger membership, reads only that
  proposal/extraction and rebuilds the existing bounded interpretation context.
- Add internal-only category direction scope; select active eligible entries,
  cap at 50, map opaque c0..c49 keys locally. Unknown direction/<2 options skips.
- Category names are the available criteria descriptions; no invented metadata.
- Evidence sends only extracted merchant/item descriptions. Typed entries send
  only grounded merchant_display_name, else source_name; neither means skipped.
  User decision 2026-10-29 resolves privacy: no raw input/OCR, notes or redaction.
  Never send structured prices/money, payment metadata, history, images or UUIDs.
- Thin httpx adapter uses verified /alpha/decisions, strict extra-forbid response
  models, exact Decimal JSON parsing, 10s deadline, bounded body, no redirects,
  environment proxies or client retries. One transient retry inside shadow only.
- Feature off requires no provider config and schedules nothing. On validates
  HTTPS base endpoint, secret and dated model at API/worker startup.
- New table is shadow-only: unique proposal, direct ledger FK and same-ledger
  composite proposal/category FKs, bounded numeric/status checks and ledger index.
- Commit a failed observation before external IO as an idempotent claim; update
  only that observation on success/skip. A crash stays failed; no duplicate calls.
- Do not hold a DB transaction during network IO. Sanitized fixed logs only.
- Report is a privileged DB-operator CLI with an explicit --ledger selector.
  Scope every join; stream results; use largest accepted allocation (UUID ties),
  Unclassified as a class, and original Gemini Argon allocations for comparison.
- Report Decimal accuracy in four confidence buckets, Argon accuracy/agreement
  on the same accepted cohort, status counts, known total cost and missing costs.
- Migration 0016 follows 0015; additive upgrade preserves all prior rows. Old code
  ignores the table. Disable/drain shadow before rollback; downgrade drops only it.
- Tests: fake-transport shape/privacy/drift/bounds; mapping; publication isolation;
  membership/ledger/duplicate fences; report arithmetic; populated PG/SQLite up/down.
- Add opt-in synthetic live smoke for supervisor only; never run it here.
- Scope: shadow module/model/migration/job, two publication hooks, startup config,
  context metadata, scripts, env names, tests and docs. No frontend/dependencies.
- Independent design and final security/quality reviews; focused then full tests
  on assigned PostgreSQL/Redis only, lint/format/mypy; record sandbox failures.

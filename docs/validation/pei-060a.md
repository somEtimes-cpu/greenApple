# PEI-060a validation and supervisor handoff

Status: done — independent FULL review closed; sandbox-only validation limits below.
Backend only; no frontend or API response shape changes; correction FIELDS unchanged.
[Design/plan](../superpowers/specs/2026-10-31-pei-060a-merchants-items-design.md)
and [ADR-0026](../adr/0026-ledger-scoped-merchants.md) record scope and rollout.

- Files: merchant model/resolver, transaction item/source models, proposal item
  persistence, existing transaction/proposal writers, migration 0018, operator
  backfill, three new test modules, affected historical/cleanup fixtures and docs.
- Normalization: NFKC → casefold → whitespace collapse/trim; empty → no merchant.
  Punctuation/emoji retained; canonical first trimmed display name; no fuzzy match.
  TEXT normalized names preserve Unicode expansion; extreme 255-character inputs
  including compatibility compounds passed actual PostgreSQL unique insertion.
- Shared create covers manual/accept; changed PATCH names resolve or clear identity.
  Caller-owned INSERT ON CONFLICT + scoped SELECT; same-ledger composite FK.
- Pending accept alone saves validated server items: ordered raw descriptions,
  exact NUMERIC(19,4) fields, confidence, active scoped categories, unconfirmed state.
  Sources are restricted to the proposal ledger/bundle (including uppercase UUIDs);
  malformed/foreign sources are discarded. Bounding boxes retain decimal strings.
  page_index is null because ExtractedItemSource has no page field.
- 0018 follows 20261031_0017, schema only; populated PostgreSQL/SQLite up/down and
  PostgreSQL metadata parity passed. Old transaction values survive round trips.
  Drain old writers before new code/backfill. Retain schema on application rollback
  and keep old writers drained/read-only. Real-data downgrade loses enrichment.
- Backfill: `uv run scripts/backfill_merchants.py --ledger UUID` or `--all` from
  backend; existing environment supplies DATABASE_URL and DEFAULT_LEDGER_TIMEZONE.
  500-row locked pages, scoped null-only updates, per-page commits, count-only output.
  Fixture: 501 own rows → (501 updated, 1 merchant), repeat → (0, 0); other ledger
  unchanged until `--all` → (1, 1), repeat → (0, 0). No demo backfill run by lead.
  Actual CLI on disposable PostgreSQL fixtures printed
  `transactions_updated=2 merchants_created=1`, then `transactions_updated=0 merchants_created=0`;
  `--all` printed (1, 1), then (0, 0); names never appeared.
- New tests: 30 cases cover normalization, Unicode expansion, races, manual/text/
  evidence writes, owner/member/foreign access, category/source fences, Decimal
  precision, replay, late failure rollback, client field rejection and migrations.
- Focused: 183 passed; final all-new-tests + complete transaction concurrency module:
  **57 passed** (14.40s). Historical allocation/provenance regression: 57 passed.
- FULL `python -m pytest -q --tb=short`: **3386 passed / 88 failed**, 848.09s.
  Reused main-checkout virtualenv misdirected child-process application imports;
  two attempted interrupts were caught by RQ and surfaced as test failures.
  Rerunning all 88 failures in a worktree-bound temporary runtime gave **54 passed /
  34 failed** (101.70s). Two remaining audit/witness barrier fixtures now preseed
  their shared merchant, since first-merchant insertion intentionally serializes;
  all assertions stay intact and both passed in the final 57-test run above.
- Residual **32 sandbox failures**, separately: test_acceptance_process.py (6, `ps`
  denied), test_frontend_transaction_privacy.py (26, same process-runner dependency).
  No all-green FULL claim. Supervisor rerun outside sandbox: `python -m pytest -q
  --tb=short tests/test_acceptance_process.py tests/test_frontend_transaction_privacy.py`.
- Ruff check and format: passed (306 files); git diff --check passed.
- `python -m mypy --no-incremental app tests`: **passed, 298 sources**, with fresh
  temporary cache and worktree-bound runtime. The reused main-checkout runtime
  reported four eval_semantic errors on both starting HEAD and this worktree.
- Independent FULL design/code/security review passed: ownership, tenant fences,
  atomicity, compatibility, readability, bounded IO, affected callers and fixtures.
  Reviewer ran 13 normalization cases; in-memory casefold mutation failed two.
- Direct `ps -eo pid,ppid,pgid,stat,comm` is denied by this sandbox.
- Assigned services only: PostgreSQL 55432 / pei_supervisor_c_test, Redis 56379/13;
  assigned DB reset before runs. Temporary runtime reuses installed dependencies
  and explicitly imports this worktree, including subprocess tests; no dependencies added.
- No live provider calls, .env reads, git writes, remote runs or deployment.
- Proposed commit: `feat(pei-060a): persist ledger-scoped merchants and accepted items`.

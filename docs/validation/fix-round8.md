# Round 8: historical migration and privacy regression repair

Scope: `codex/fix-round8`, after integration of PEI-101/102 migration
`20261101_0026`. Changes are confined to backend test support and expectations;
no application code, migration, financial data, or dependency changes.

## Root causes

The eight requested files reproduced **10 failures, 38 passes** before the fix.

| Failure | Observed cause | Repair |
| --- | --- | --- |
| Audit upgrade (`0005` → `0006`) | Seven/eight-table snapshots selected current ORM `User.mfa_required` against an older schema. PostgreSQL rejected the missing column. | Reflect the actual `users` table, as already done for evolving transaction provenance. |
| Monthly target upgrade (`0006` → `0007`) | Same missing-column query in the aggregate snapshot. | Same shared snapshot repair. |
| Payment-method upgrade (`0002` → `0003`) | Its local predecessor reader also selected the current `User` model. | Reuse the reflected row reader for users. |
| Transaction upgrade (`0003` → `0004`) | Same missing-column query in the predecessor snapshot. | Same shared snapshot repair. |
| Evidence upgrade (`0007` → `0008`) | Head metadata expected two deletion tables, two associated indexes, the MFA column, and nullable actors introduced by `0026`. | Extend the existing later-object exclusions for the two tables and MFA column. Copy expected metadata and retain `NOT NULL` on both historical actor columns. |
| Allocation privacy, `migration-long` and `migration-full` | The predecessor snapshot failed before the mutation armed (`unarmed_or_wrong_detector`). | Repair the snapshot, leaving the mutation and disclosure checks unchanged. |
| Transaction privacy, `history-long` and `history-full` | The predecessor snapshot failed before the second-read mutation armed (`unarmed_or_unrestored`). | Same snapshot repair; preserve the real migration caller and private-report boundary. |
| Transaction sensitivity, `history_mutant` | Same early snapshot failure prevented the intended mutation/detection/restoration cycle. | Same snapshot repair; preserve baseline, mutation, and restoration requirements. |

The history cases exercise migration preservation, not the PEI-083 history query.
No HTTPS-guard or dependency regression was found in these failures.
The category-preference check constraint is in an already-excluded later table.

## Guarantees retained

- Exact predecessor rows, schema inventories, upgrades, downgrades, re-upgrades,
  and table-count checks are unchanged.
- Historical actor nullability remains checked, rather than excluding actor
  columns. The comparison uses a copy and never mutates application metadata.
- Reflected snapshots retain every column present at the tested revision.
  `test_complete_snapshots_observe_mfa_policy_at_head` changes only the MFA flag
  (preserving `updated_at`) and proves all three readers see it while other
  table snapshots remain unchanged.
- Snapshot ordering remains by primary key; private wrappers, redacted snapshot
  representations, repeatable-read transactions, and privacy controls remain.
- The existing proposal-provenance observer uses the renamed shared row reader.
  Its populated upgrade/downgrade and provenance-change tests also run.

## Validation

Database: supervisor `pei_supervisor_d_test` on `127.0.0.1:55432`; Redis DB 12 on
`127.0.0.1:56379`. The normal harness owns temporary sibling test databases.
The old `pei_101_validation_guard` plugin is not used.

Reset before each PostgreSQL run:

```sh
docker exec pei-sup-pg sh -c 'dropdb -U postgres --if-exists --force pei_supervisor_d_test; createdb -U postgres pei_supervisor_d_test'
```

With the supervisor-provided `PEI_TEST_DATABASE_URL` and `PEI_TEST_REDIS_URL`
exported, run from `backend/`:

```sh
export UV_CACHE_DIR=/private/tmp/pei-fix-r8-uv-cache
export PYTHONPATH=tests:.
../.venv/bin/python -m pytest -q \
  tests/test_audit_events_postgres.py \
  tests/test_evidence_migrations_postgres.py \
  tests/test_monthly_target_migrations_postgres.py \
  tests/test_payment_method_schema_postgres.py \
  tests/test_transaction_migrations_postgres.py \
  tests/test_allocation_privacy.py \
  tests/test_transaction_privacy.py \
  tests/test_transaction_sensitivity.py \
  tests/test_transaction_support.py \
  tests/test_proposal_accept_migrations_postgres.py
../.venv/bin/python -m ruff check .
../.venv/bin/python -m ruff format --check .
../.venv/bin/python -m mypy app tests
```

- Focused run above: **59 passed** (94.51 seconds).
- Ruff: passed. Ruff format: **402 files already formatted**.
- mypy: **no issues in 388 source files**.
- Full backend collection: **4,233 passed, 29 sandbox failures, 4 deselected**
  (1,127.35 seconds). No skips and no non-sandbox failures. All requested
  migration/history tests passed. The run reported 98 warnings (Starlette HTTPX
  deprecation, duplicate OpenAPI operation IDs, and SQLite index reflection).
- `git diff --check`: passed. No git writes were performed.

After another reset, the full collection command is:

```sh
../.venv/bin/python -m pytest -q -ra \
  -k 'not test_browser_financial_failure_artifacts and not test_currency_catalog_and_packaging'
```

This excludes only the three browser-artifact cases and the wheel-build case,
under the earlier no-browser/no-build instruction. It does not exclude any
sibling-database, migration, native privacy, sensitivity, or process-ownership tests.
Supervisor command for the environment-limited tests and the four browser/build
exclusions, after another database reset, from `backend/` outside the sandbox:

```sh
PYTHONPATH=tests:. ../.venv/bin/python -m pytest -q \
  tests/test_acceptance_process.py \
  tests/test_frontend_transaction_privacy.py \
  tests/test_transaction_currency.py::test_currency_catalog_and_packaging
```

### Sandbox failures (29)

- `test_acceptance_process.py::test_command_owns_ordinary_and_detached_descendants`
  for `timeout`, `success`, `failure`, `interruption`, and `uncooperative` (5).
- `test_acceptance_process.py::test_launch_failure_is_sanitized_without_exception_context`
  (1).
- `test_frontend_transaction_privacy.py::test_native_financial_failure_reports`
  for `setup`, `validation`, `operation`, `commit`, `observer`, `cleanup`,
  `scanner`, `interrupt`, `exit`, `skip`, and `passing`, each with `long` and
  `full` traces (22).
- `test_frontend_transaction_privacy.py::test_financial_native_disclosure_is_detected_and_restored`
  (1).

The first six report `PermissionError: [Errno 1] Operation not permitted: 'ps'`.
The other 23 enter the same `run_acceptance_command` → `_owned_pids` launcher
before any child test can run; their private boundary reports `runner_error`.
A separate `passing-long` diagnostic, after a database reset, wrapped that scan
only to report the exception type/errno/program and re-raise it unchanged. It
confirmed `PermissionError`, errno `1`, program `ps`, before child launch.
The diagnostic lives only in `/private/tmp`; no process safeguards were bypassed
or test outcomes suppressed. These bodies still need the supervisor's run
outside the sandbox.

The earlier guard had hidden the 23 native cases as sibling-database skips.
They are now attempted and reported separately from the repaired regressions.

# PEI-030 implementation plan

**Goal:** Persist ordered evidence metadata with database-enforced ledger ownership.
**Architecture:** Existing typed model registry, one additive Alembic revision,
and small read primitives taking LedgerAccess in caller-owned transactions.
**Stack:** Python 3.12, SQLAlchemy 2, Alembic, PostgreSQL 17, pytest, Ruff, mypy.
**Spec:** ../specs/2026-10-18-pei-030-evidence-schema-design.md
**Execution:** Lead implements inline; one independent final/security review.
No git writes, deployment or approval pauses. Existing staged files are unrelated.

## Scope map

- New `backend/app/models/evidence.py`: bundle/file records and status enum.
- Modify `backend/app/models/__init__.py`: export/register models.
- New `backend/alembic/versions/20261018_0008_evidence.py`: expand/rollback.
- New `backend/app/evidence/service.py`: authorized scoped reads and bounds.
- New `backend/tests/test_evidence_schema_postgres.py`: raw constraint tests.
- New `backend/tests/test_evidence_service_postgres.py`: real membership/read tests.
- New `backend/tests/test_evidence_migrations_postgres.py`: owned migration cycle.
- Update `test_transaction_models.py` table inventory and `test_migrations.py`
  smoke assertions; existing callers/HTTP/financial contracts do not change.
- Update stale inventories in `test_identity_postgres.py` and
  `test_tenant_harness_http.py`; preserve the fixture's actual migration revision.
- Update PEI-030 status and add `docs/validation/pei-030.md` after verification.

## Review focus

Foreign bundle with a valid own-ledger context; child or parent ledger changes;
duplicate positions during reorder; malformed hashes and metadata via raw SQL;
populated predecessor surviving rollback. Each is covered below.

## Task 1 — Schema and migration

1. Write registry/constraint/migration tests first; run and observe missing schema.
2. Implement EvidenceBundle, EvidenceFile and EvidenceBundleStatus per spec;
   register exports and add revision 0008 without touching predecessor objects.
3. Update inventory/smoke callers; run focused schema/migration tests in Docker
   Postgres and SQLite smoke. Expected: constraints and staged swaps enforced,
   exact predecessor rows/schema preserved; re-upgrade matches metadata.

## Task 2 — Authorized reads

1. Write tests resolving real membership for owner/editor/viewer and unrelated
   user; assert scoped lookup, ordering, pagination, foreign/missing errors,
   denied revoked membership, invalid bounds and no service commit.
2. Implement get_evidence_bundle_for_ledger and list_evidence_files_for_bundle
   using LedgerAccess, existing role guard and caller-owned transactions.
3. Run focused tests. Expected: exact authorized rows/order and no foreign rows.

## Task 3 — Review and validation

1. Run backend tests with PEI_TEST_DATABASE_URL on disposable Docker Postgres;
   run Ruff check/format and strict mypy via the repository's Make targets.
2. Independent review of task diff against spec, SECURITY and AGENTS; fix
   material findings and rerun affected checks, then record evidence ≤60 lines.
3. Update PEI-030 status; report handoff, migrations, review and commit proposal.

Execution: schema/read tasks passed; independent review complete. One review
finding (stale revision assertion) fixed RED→GREEN. Final focused run: 74 passed.
Full-run environmental failures and corrected inventory failures: see validation.

# PEI-010 User, Ledger, and Membership Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the PostgreSQL-authoritative user, ledger, and ledger-membership schema with a portable SQLite migration smoke path.

**Architecture:** SQLAlchemy 2 typed mappings define the three domain models, while one Alembic revision creates the Milestone 1 schema from the empty Milestone 0 baseline. Database constraints enforce identity, role, membership, foreign-key, and currency invariants; pytest exercises the migration against SQLite and a clean real PostgreSQL test database.

**Tech Stack:** Python 3.12, SQLAlchemy 2, Alembic, psycopg 3, PostgreSQL, SQLite, pytest, Ruff, mypy

**Spec:** `docs/superpowers/specs/2026-09-28-pei-010-user-ledger-membership-design.md`

## Global Constraints

- Implement only PEI-010; no provisioning, auth services, categories, APIs, or PEI-011+ work.
- PostgreSQL is authoritative; SQLite is only the portable migration smoke path.
- Use UUID primary keys and timezone-aware SQL timestamp types.
- `ledgers.base_currency` is `NOT NULL`, has server default `USD`, and enforces exactly three characters with a portable database check such as `length(base_currency) = 3`.
- Do not add currency lookup tables, broader currency validation, or `updated_at` triggers.
- `ledger_memberships.user_id` has an index.
- The PostgreSQL test fixture must refuse suspicious or non-test database targets and require an empty schema before migrating; it must never clean an existing schema automatically.
- SQLite checks migration portability and timezone-aware column metadata; only PostgreSQL proves timezone-aware datetime round trips.

## Review Focus

- Invalid and valid role strings: PostgreSQL accepts only `owner`, `editor`, and `viewer`.
- Membership integrity: PostgreSQL rejects duplicates and both kinds of dangling foreign key.
- Identity integrity: PostgreSQL rejects duplicate `auth_subject` values.
- Currency boundaries: PostgreSQL supplies `USD` and rejects null, shorter, or longer values.
- Timestamp behavior: timestamps use timezone-aware SQL types and PostgreSQL returns aware values.

---

### Task 1: Put PEI-010 on its completed prerequisite baseline

**Files:**
- Preserve: `docs/superpowers/specs/2026-09-28-pei-010-user-ledger-membership-design.md`
- Preserve: `docs/superpowers/plans/2026-09-28-pei-010-user-ledger-membership.md`

- [ ] **Step 1: Confirm the branch delta contains only the approved PEI-010 documents**

Run: `git log --oneline pei-001-initialize-monorepo..HEAD && git status --short`

- [ ] **Step 2: Rebase the PEI-010 documentation commits onto `pei-005-github-ci`**

Run: `git rebase --onto pei-005-github-ci pei-001-initialize-monorepo`

- [ ] **Step 3: Confirm PEI-002 through PEI-005 and both PEI-010 documents are present**

Run: `git log --oneline --decorate -10 && test -f backend/tests/test_tooling.py && test -f docs/superpowers/specs/2026-09-28-pei-010-user-ledger-membership-design.md`

### Task 2: Add models and the initial migration test-first

**Files:**
- Create: `backend/app/db/base.py`
- Create: `backend/app/models/identity.py`
- Create: `backend/app/models/__init__.py`
- Create: `backend/alembic.ini`
- Create: `backend/alembic/env.py`
- Create: `backend/alembic/script.py.mako`
- Create: `backend/alembic/versions/20260928_0001_users_ledgers_memberships.py`
- Create: `backend/tests/test_identity_models.py`
- Create: `backend/tests/test_migrations.py`
- Modify: `.env.example`

**Interfaces:**
- Produces: `app.db.base.Base`, `app.models.User`, `app.models.Ledger`, and `app.models.LedgerMembership`.
- Produces: Alembic revision `20260928_0001` from `base` to the PEI-010 schema.
- Consumes: `DATABASE_URL` in the Alembic environment.

- [ ] **Step 1: Write failing model tests**

Add tests that persist and retrieve all three typed models through SQLite, prove all required fields map correctly, and assert timezone-aware SQL column types plus the membership `user_id` index metadata. Do not assert timezone-aware SQLite datetime round trips.

- [ ] **Step 2: Run the model tests and verify they fail because the model modules do not exist**

Run: `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_identity_models.py -v`

- [ ] **Step 3: Implement the minimal typed models**

Use named database constraints, a composite membership primary key, `DateTime(timezone=True)`, a role string check, and `length(base_currency) = 3`. Give `base_currency` the database default `'USD'`; give timestamps database defaults without update triggers.

- [ ] **Step 4: Run the model tests and verify they pass**

Run: `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_identity_models.py -v`

- [ ] **Step 5: Write the failing SQLite migration smoke test**

Add a test that configures a temporary SQLite database, upgrades from empty `base` to `head`, verifies the three tables exist, downgrades to `base`, and verifies they are removed.

- [ ] **Step 6: Run the migration smoke test and verify it fails because Alembic is not configured**

Run: `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_migrations.py -v`

- [ ] **Step 7: Add the minimal Alembic environment and initial migration**

The migration must create users, ledgers, then memberships and reverse that order on downgrade. Add `DATABASE_URL=` to `.env.example` without credentials.

- [ ] **Step 8: Run both focused test files and verify they pass**

Run: `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_identity_models.py backend/tests/test_migrations.py -v`

### Task 3: Prove constraints on real PostgreSQL

**Files:**
- Create: `backend/tests/test_identity_postgres.py`

**Interfaces:**
- Consumes: `PEI_TEST_DATABASE_URL`, pointing to a clean PostgreSQL database.
- Consumes: Alembic revision `20260928_0001` and the SQLAlchemy models from Task 2.

- [ ] **Step 1: Write PostgreSQL integration tests**

The test fixture must refuse a non-PostgreSQL URL and suspicious or non-test database names, require an empty schema, apply `base` to `head`, and downgrade after the session. It must not clean an existing schema automatically. Tests must cover every Review Focus item, including retrieved timezone-aware timestamps and the actual `ledger_memberships.user_id` index.

- [ ] **Step 2: Run against an empty real PostgreSQL test database and inspect actual results**

Run: `PEI_TEST_DATABASE_URL='<ephemeral PostgreSQL URL>' uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_identity_postgres.py -v`

- [ ] **Step 3: Make only minimal model or migration corrections exposed by actual PostgreSQL failures, if any**

Do not weaken PostgreSQL assertions to accommodate SQLite behavior.

- [ ] **Step 4: Re-run PostgreSQL integration tests and verify they pass**

Run: `PEI_TEST_DATABASE_URL='<ephemeral PostgreSQL URL>' uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_identity_postgres.py -v`

- [ ] **Step 5: Commit the coherent PEI-010 implementation**

Stage only PEI-010 files, inspect the staged diff for secrets, and commit with `feat: add user ledger membership schema`.

### Task 4: Final acceptance verification

**Files:** None

- [ ] **Step 1: Run the complete backend suite with PostgreSQL enabled**

Run: `PEI_TEST_DATABASE_URL='<ephemeral PostgreSQL URL>' make test-backend`

- [ ] **Step 2: Run Ruff**

Run: `make lint-backend`

- [ ] **Step 3: Run mypy**

Run: `make typecheck-backend`

- [ ] **Step 4: Re-run the explicit SQLite smoke and PostgreSQL integration paths**

Run the two focused pytest commands from Tasks 2 and 3 against fresh databases.

- [ ] **Step 5: Inspect final scope and report the exact commit**

Run: `git status --short && git diff pei-005-github-ci...HEAD --stat && git rev-parse HEAD`

Expected: only approved PEI-010 documents, schema, migration configuration, models, and tests differ from the prerequisite branch; `.worktrees/` remains untouched and untracked.

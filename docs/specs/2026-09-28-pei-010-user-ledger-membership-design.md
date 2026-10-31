# PEI-010 User, Ledger, and Membership Schema Design

## Scope

PEI-010 introduces only the persistence foundation for users, ledgers, and
ledger memberships. It does not add provisioning, authentication services,
categories, API routes, or other PEI-011+ behavior.

The implementation branch will first incorporate the completed PEI-002 through
PEI-005 prerequisite commits from `pei-005-github-ci`.

## Schema

Use SQLAlchemy 2 typed mappings and an Alembic migration for:

- `users`: UUID primary key, unique required `auth_subject`, optional `email`
  and `display_name`, and timezone-aware `created_at`/`updated_at` timestamps.
- `ledgers`: UUID primary key, required `name`, required three-character
  `base_currency` defaulting to `USD`, required `timezone`, and timezone-aware
  `created_at`/`updated_at` timestamps.
- `ledger_memberships`: composite primary key `(ledger_id, user_id)`, foreign
  keys to ledgers and users, required constrained-string role (`owner`,
  `editor`, or `viewer`), timezone-aware `created_at`, and an index on
  `user_id` for membership lookup.

Database constraints are authoritative. Use a string `CHECK` constraint for
roles rather than a PostgreSQL enum so the allowed values remain explicit and
the migration stays simple and portable.

## Migration and Configuration

Add the minimal Alembic environment and one initial revision that upgrades the
Milestone 0 empty-schema baseline to the PEI-010 schema. Runtime database
configuration comes from `DATABASE_URL`; no credentials are committed.

The downgrade removes only the three tables introduced by this revision, in
foreign-key-safe order.

## Verification

Tests exercise real database behavior rather than inspecting source text.

Fast SQLite smoke verification will apply the Alembic migration and exercise
the portable schema path. PostgreSQL is authoritative for final acceptance: a
test database will be created or supplied by the validation environment, the
migration will be applied from the empty Milestone 0 baseline, and integration
tests will prove:

- all three valid membership roles can be inserted;
- an invalid role is rejected by the database;
- duplicate `(ledger_id, user_id)` membership is rejected;
- invalid user and ledger foreign keys are rejected;
- duplicate `users.auth_subject` values are rejected;
- stored timestamps are timezone-aware;
- ledger timezone and base currency are required; and
- the `ledger_memberships.user_id` index exists.

Final validation runs pytest, Ruff, mypy, the SQLite migration smoke test, and
the PostgreSQL migration/integration test. PostgreSQL verification must not be
reported as passing unless it ran against a real PostgreSQL instance.

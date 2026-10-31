# R01: shared HTTP and database transaction boundaries

Scope: backend transport and transaction ownership only; preserve all wire contracts.
No schema, financial, authorization, frontend, or implementation-order changes.
Plan: capture OpenAPI; extract owners; migrate callers/test seams; review; full suite.

`app/http/` separates errors/routes, input parsing, session execution, and schemas.
Routers retain resource schemas, limits, validation, and exception mapping data.
Configured partials bind resource policy without duplicating transport implementations.
One ApiError handler publishes the fixed envelope, no-store, and 503 retry header.
GuardedRoute preserves HTTP errors/disconnects and sanitizes unexpected exceptions.
Session execution publishes only after session/worker cleanup; cancellation propagates.
Monthly target preserves its explicit worker-disconnect passthrough.
Strict transaction/target headers and legacy category/payment headers remain distinct.
Evidence reorder retains its content-type-only rule and 422 media response.
Category/evidence retain native Pydantic JSON; payment rejects duplicate/nonfinite
constants; transaction/target also reject every numeric token before validation.
Raw-empty and parsed-query checks remain distinct; strict and legacy UUID rules remain.
Request schemas inline existing local definitions; before/after OpenAPI bytes must match.

`app/db/transaction.py` owns clean-session checks, transaction settings, commit/rollback,
and transient availability classification; callers choose isolation/read-only/error type.
Keep psycopg/non-autocommit checks here for everyone: a logical Session BEGIN cannot
roll back driver-autocommitted writes. Transaction/report/target already enforced this.
Authorization preserves engine UTC and its frozen three-statement setup (`utc=False`).
Other callers retain SET LOCAL UTC; no deployment/default settings are changed.
Category/Cash conflict mapping and context's broad DB-failure translation stay local.

Removed checks: transaction/target parser object/None guards rely on model_validate.
Query cardinality relies on shared allowed/duplicate checks and required fields;
target required keys rely on TargetSelectionQuery. No service-entry checks removed.
Kept candidates: service model revalidation (worker/model_construct callers), primitive
role checks (independent callers), stored-output checks (DB lacks full DTO guarantees),
and transaction create's repeated validation (preserves pre-DB rejection precedence).

Proof: Ruff/mypy passed; independent design and implementation/security reviews approved.
Full pytest: 2,772 passed; 32 unchanged harness tests blocked by sandbox denial of `ps`.
OpenAPI bytes identical; HTTP/API/security expectations unchanged; test hooks relocated.
Risk: this preserves existing parser-policy differences rather than tightening inputs.

# R02 — Typed service results

- Scope: backend response paths only; retain the existing wire contract and SQL policies.
- Services return their existing validated Pydantic response models, with frozen configs.
- Build the validated, frozen response model inside the owner before commit; return only after acknowledgement.
- Caller-owned primitives remain provisional until their owner commits; no ORM objects escape.
- Upload model construction moves into its existing rollback-protected transaction before commit.
- HTTP uses one `app/http/responses.py` helper to serialize without revalidation.
- Preserve Pydantic field order, exclusions, money/timestamps, UTF-8, status and headers.
- Serialization failures/warnings get a fixed private 500; they cannot roll back an acknowledged commit.
- Remove `CreatedTransaction`: its ID already belongs to `TransactionDetail`.
- Upload enqueue uses the returned ID directly, removing JSON parsing/revalidation.
- Proposal replay retains its scoped detail read: the accepted branch has only an ID,
  and the existing separate REPEATABLE READ snapshot is needed for coherent children.
- Newly accepted proposals reuse the provisional detail after the shared commit.
- Retain input, stored-state, money, authorization, locking and commit checks.
- Frozen Pydantic configs prevent field reassignment; existing list fields stay lists
  to preserve schemas. They are detached values and HTTP never mutates them.

Plan and proof:
1. Capture `app.openapi()` in `/tmp/r02-openapi-before.json` and map all callers.
2. Convert services/contracts and routers together; amend ADR-0009 and matching ADR text.
3. Update direct service tests to typed models; move validation fault hooks to
   model construction and serialization privacy hooks to the HTTP boundary.
4. Prove exact representative bytes/headers, no HTTP revalidation and frozen results;
   retain HTTP/API/security expectations and commit/cleanup sensitivity assertions.
5. Run Ruff, format check, mypy app/tests and full pytest against the disposable
   supervisor DB/Redis; separately report sandbox `ps` failures.
6. Obtain independent code/security review, fix findings and verify OpenAPI byte equality.

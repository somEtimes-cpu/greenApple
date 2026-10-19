# PEI-020 Category Schema and API Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans or superpowers:subagent-driven-development task-by-task, only after implementation is explicitly authorized. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Expose the existing ledger-scoped categories through a small real-auth API, preserving system fallback, tenant isolation and safe provisioning after customization.

**Architecture:** Unchanged PEI-011/013 dependencies establish LedgerAccess before category ID, query or request-body validation. A bounded streaming HTTP boundary passes strict DTOs into category services owning fresh PostgreSQL transactions; HTTP success is constructed only after confirmed commit. Provisioning runs its unchanged graph classification first; established accepted owner-ledger branches then check the system fallback without repair.

**Tech Stack:** Existing Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, psycopg/PostgreSQL, pytest, Ruff and strict mypy. No dependency or migration additions.

**Spec:** [Approved PEI-020 design](../specs/2026-10-04-pei-020-category-schema-api-design.md), with the required design clarifications and conditional-plan corrections incorporated.

**Status:** Approved; implementation of Tasks 1–4 authorized by the user on 2026-10-04. Requirements are unchanged.

**Execution baseline confirmation:** `pei-015-frontend-session` resolves to the user-named accepted predecessor `8342518fe1ec5e937335a19ebd7da8f99fcc98a3`. Runtime source, dependencies, migrations and configuration match that exact commit. The descendant PEI-020 design and local-demo documentation are preserved; there is no predecessor application delta to reconcile. Work proceeds on `pei-020-category-api` and stops after PEI-020. This records the user's sequencing instruction, not a new PEI-015 review or rewrite of its historical acceptance evidence.

**Source baseline reconciliation:** PEI-015 branch tip is `8342518fe1ec5e937335a19ebd7da8f99fcc98a3`. Its validation and ticket records still say user acceptance is pending. Current HEAD when planning began was `ea754ec8bd5a22984486ed54572113a510dde5e9`; the intervening changes are only the PEI-020 design, README and local-demo guide. Backend/frontend source matches `8342518` exactly. Before execution, confirm the final accepted PEI-015 SHA and reconcile the branch against it; if it differs, inspect that delta and reconcile affected requirements. Do not re-review, modify, merge or declare acceptance of PEI-015 as part of this plan.

## Global Constraints

- Backend categories only: GET collection, POST, PATCH item, DELETE item. No detail/bulk/reorder endpoint, frontend category UI, financial tables/APIs, targets, memberships/invitations, audit table/outbox or later-ticket work.
- Preserve schema/migration head `20260930_0002`, the single 21-category manifest and the meaning of `seed_default_categories` / `check_default_categories`. No marker, backfill, schema change or dependency upgrade.
- Run PEI-012's existing graph classification unchanged first: preserve user-row serialization, structural checks, membership counts/branches, shared/ambiguous/non-owner boundaries and no-additional-ledger decisions. Category validity cannot make a rejected graph acceptable. Preserve metadata refresh and response ordering.
- Full 21-row seeding is used only for newly created ledgers in `/me`. Within already accepted established owner-ledger branches, missing or incompatible Unclassified gives 409 provisioning_state_conflict without repair or partial writes. Non-owner handling is unchanged. Never restore ordinary defaults or reconstruct the system fallback in an established ledger.
- GET requires viewer; POST/PATCH/DELETE require editor at both HTTP and service entry. Owner has the same category capabilities as editor. Use only LedgerAccess; no redundant user/ledger/role authority arguments.
- Every resource read/update uses the authorized ledger predicate. A foreign item ID under an authorized ledger is the same private 404 as a missing item, independently of wrong-ledger-path tests.
- No hard deletion. DELETE deactivates, PATCH reactivates; inactive names remain unique. All valid mutations of is_system rows fail 409, even no-ops; no owner override. Direction is creation-only.
- Names: strict string, outer `str.strip()`, 1–100 code points, no retained controls/NUL/surrogates, no Unicode normalization or internal-space collapse. PostgreSQL lower-name uniqueness is authoritative; Unclassified is reserved.
- sort_order is a strict signed 32-bit integer, default 0 at creation; PATCH is omitted-means-unchanged, rejects null/empty/unknown/immutable fields. is_active is strict boolean, PATCH-only; POST creates active ordinary rows.
- List filter `status=active|inactive|all`, default active. Order `is_active DESC, sort_order ASC, lower(name) ASC, id ASC`. No pagination, ETag/version, lost-update detection or generic automatic mutation retry.
- Capture category_id and category query parameters as raw Request input; validate only after PEI-011/013 authentication and ledger/minimum-role authorization. No automatic UUID/Literal/Query validation may emit category 422 responses before that boundary.
- POST/PATCH body limit **4,096 received bytes**. Enforce cumulatively while streaming before decoding/parsing; never trust Content-Length alone or buffer the full body first. Oversize is safe 413 with no category checkout/write.
- Category services use their own READ COMMITTED transactions, list READ ONLY / mutation READ WRITE, with local lock 5s / statement 10s settings before ORM SQL. No shared membership lock or cache.
- Detached DTO/JSON preparation may precede commit. Service results, HTTP success construction and ASGI success emission must follow confirmed commit. Failed/uncertain commit exposes no prepared success and triggers no compensating delete.
- Category responses explicitly use no-store. Preserve PEI-011/013 envelopes, challenges and narrow availability classification. New category errors never disclose payloads, names, IDs, SQL details or exception representations.
- Use real JWT verification, mocked JWKS transport and guarded PostgreSQL for acceptance. Preserve exact scenario ownership and FK-safe cleanup. No production test flags, arbitrary sleep-based race claims or auth overrides.

## Review Focus

1. Graph classification must precede fallback checks and remain independent of category validity; missing fallback must never trigger repair in an established ledger (Task 1).
2. Chunked, absent-length or understated-length input must fail at 4,097 bytes without whole-body buffering or parsing before authorization (Task 3).
3. A prepared category DTO must never escape as success while COMMIT is held, fails, or has an uncertain result—including a bodyless 204 (Tasks 2–3).
4. A foreign category ID inside an authorized ledger must neither expose the row nor change it; list status filters and protected-row conflicts must not reveal foreign data (Task 4).
5. Failed POST response handling must clean only its test-created exact IDs, while raw validation/DB errors and test assertions must not leak private input (Tasks 3–4).

## File map

| File | Responsibility |
|---|---|
| Modify `backend/app/categories/defaults.py` | Add narrowly named read-only system fallback checker; preserve existing full-manifest entry points. |
| Modify `backend/app/provisioning/service.py` | Substitute system-only work in existing established-ledger branches; preserve graph classification. |
| Modify `backend/tests/test_categories_postgres.py`, `test_provisioning_postgres.py`, `test_me_http.py` | Fallback/graph/default-edit compatibility tests and explicitly revised ordinary-manifest expectations. |
| Create `backend/app/categories/contracts.py` | Strict request/public response DTOs and fixed domain errors. |
| Create `backend/app/categories/service.py` | Four LedgerAccess-required operations, scoped SQL, role/transaction/system checks and detached response preparation. |
| Create `backend/app/categories/http.py`; modify `backend/app/main.py` | Production router, bounded body reader, fixed error mapping/OpenAPI and post-commit HTTP response construction. |
| Create `backend/tests/test_category_contracts.py`, `test_category_service_postgres.py` | Pure DTO/classification checks and real service/transaction/rollback tests. |
| Create `backend/tests/test_category_http.py` | Actual route contracts, stream/response gates, auth ordering, OpenAPI and privacy tests; small test-local helpers reusable by category tests. |
| Create `backend/tests/test_category_isolation_postgres.py`, `test_category_concurrency_postgres.py` | Production A/B/shared-role/freshness, unique/edit races and sensitivity proof. |
| Create `docs/adr/0005-pei-020-customizable-defaults.md`; update `docs/adr/README.md` | Record the approved ordinary-default recovery change and explicit preserved graph/system boundaries. |
| Create `docs/testing/categories.md`, `docs/validation/pei-020.md`; update PEI-020 in `IMPLEMENTATION_PLAN.md` and guide link in `CODEX_START_HERE.md` | Short API/isolation guidance and actual sanitized execution evidence. |

Keep the existing seeder module in place; do not rename it or create a repository
framework merely to resolve naming. No model/migration, frontend, PEI-015 artifact,
runtime configuration, database-error-helper or auth policy change is planned.
Record new behavior in the PEI-020 ADR rather than rewriting historical evidence.

## Execution conditions

Before execution, confirm the final accepted PEI-015 SHA, reconcile any source
delta, and obtain implementation authorization. Read repository authority and the
approved design; preserve the later local-demo documentation. The checks and
commits below are future instructions, not permission to execute them now.

For each PostgreSQL pytest invocation, create a fresh empty local `pei_*_test`
database through the accepted disposable workflow. Preserve URL/empty-schema/
migration guards; do not truncate unknown state. Setup and mutations commit
explicitly; observer connections and HTTP requests use independent Sessions.
Teardown leaves Alembic metadata, so another invocation needs another fresh DB.

Use focused red/green tests per task, then the final regression set. A missing
database, skipped test, missing module/tool or timeout is not evidence of a
behavioral regression. Keep gates bounded and always release/join/clean in finally.

## Task 1: Preserve provisioning topology while allowing customized defaults

**Files:** Existing category/provisioning modules and three test files above;
new ADR and its index entry. No category API yet.

**Interfaces:**

- Existing `seed_default_categories(...)->int` and
  `check_default_categories(...)->None` retain the **full-manifest** contract.
- Add `check_system_fallback_category(*, session: Session, user_id: UUID,
  ledger_id: UUID) -> None`: resolved-owner precondition, scoped read, require the
  case-insensitive Unclassified row to be system/active/both. No writes/commit.
- Derive fallback name/scope/flags/order from the existing manifest's single
  system entry. Do not copy the taxonomy, repurpose the full checker, or make
  category routes call these helpers.

The unchanged graph decision tree must run first and remain visible in
`provision_me`. Keep the user lock, membership enumeration, `_ledger_response`
structural checks, non-owner handling and membership-count branch predicates
unchanged. Resolve the existing graph branch before category work; any existing
graph conflict must raise before the fallback checker is invoked. Only replace
category-manifest work inside a branch already accepted by that classification.
No Category read/result may choose a graph branch, bypass a conflict, promote
ownership or permit ledger creation. Keep these explicit existing branches;
do not introduce a new topology policy or generic classifier framework.

| Existing graph after accepted user lock | Category action | Ledger/membership action |
|---|---|---|
| No memberships | Full existing 21-row seed for the newly created ledger | Existing atomic Personal/owner creation |
| Exactly one owner membership; ledger has exactly that one member, accepted by existing graph checks | Check fallback only; missing/incompatible gives 409, no repair | Reuse graph; no additional ledger |
| Multiple memberships or owned shared ledger, accepted by existing graph checks | Check fallback only for each owned ledger; missing/incompatible gives 409, no repair | Preserve all existing graph/ambiguity decisions |
| Editor/viewer membership | No provisioning category check/repair | Preserve membership; never add/promote/adopt |
| Invalid/dangling graph, timezone/currency or other structural conflict | Existing conflict/rollback before category checks, regardless of fallback validity | No graph reconstruction |

- [ ] **Write failing compatibility tests.** Keep existing full-seeder tests and
  add `test_full_checker_still_requires_full_manifest` (remove Food, full checker
  still conflicts) and `test_system_checker_does_not_repair_or_require_food`.
  Add literal graph cases above, with an independent observer comparing users,
  memberships, ledgers and metadata before/after. Required cases:
  `test_established_private_missing_fallback_conflicts_without_repair`,
  `test_private_ordinary_defaults_are_not_restored`,
  `test_graph_conflict_precedes_system_fallback_check`,
  `test_shared_or_multiple_owner_missing_fallback_still_conflicts`,
  `test_incompatible_fallback_is_not_overwritten`, and
  `test_nonowner_and_orphan_graph_decisions_are_preserved`.
  For each existing graph case, vary fallback state independently (valid,
  missing, incompatible) and assert the same graph classification. Rejected
  graphs must never invoke the checker/seeder; accepted non-owner branches
  still skip category checks. Assert the full seeder is called only by the
  existing new-ledger branch, never for any established ledger.
- [ ] **Pin the expected change in old tests.** The old private recovery test
  retains Food and removes the other 20 rows; now it must return 409, retain
  Food's ID/time, preserve all rows and ledger/user metadata, and create nothing.
  Replace the shared/ambiguous missing-Food rejection fixture with missing
  Unclassified for the preserved no-repair assertion; separately prove a valid
  customized ordinary name does not cause conflict in an already accepted graph.
  These are manifest expectations, not permission to remove any structural or
  topology rejection case. Initial provisioning remains exactly 21.
- [ ] **Run red:**
  `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_categories_postgres.py backend/tests/test_provisioning_postgres.py backend/tests/test_me_http.py -q`
  against a fresh guarded database. Confirm intended missing helper/old recovery
  expectations, not fixture failures.
- [ ] **Implement only the narrow changes.** Preserve user lock, membership
  enumeration/counts, `_ledger_response` structural validation, non-owner skip,
  metadata refresh and response ordering. Run the unchanged graph decisions
  before the reduced checker; established accepted owner ledgers are read-only
  for category provisioning. Valid customization remains `existing`; missing/
  incompatible fallback conflicts and rolls back metadata with no repair.
  Keep all original full-seeder constraints,
  checks, locking and ID-preserving idempotency. Add the ADR documenting the
  ordinary-default amendment, graph-first boundary and explicit no-repair rule.
- [ ] **Run focused green**, then include
  `backend/tests/test_provisioning_concurrency_postgres.py` in a fresh invocation
  to verify 20 first-login requests still converge to one complete 21-row graph
  and full seed calls stay duplicate-free. Run backend Ruff/mypy.
- [ ] **Commit:** `feat: preserve customized defaults during me provisioning`.

## Task 2: Add strict category DTOs and scoped transactional services

**Files:** New contracts/service modules and their two test files.

**Interfaces:**

- `CategoryStatus = Literal["active", "inactive", "all"]`.
- `CategoryCreate`: name and direction_scope required; sort_order defaults to 0.
- `CategoryPatch`: omittable, non-null name/sort_order/is_active; nonempty set of
  supplied fields. Use explicit supplied-field tracking, never truthiness or
  default values to decide changes. OpenAPI must not advertise nullable fields
  if an internal omission sentinel uses None.
- Frozen `CategoryResponse`: id/name/direction_scope/is_active/is_system/
  sort_order/created_at/updated_at. `CategoryListResponse`: categories only.
  Strict/extra-forbid models, sanitized validation errors, no ORM serialization.
- `list_categories(*, access: LedgerAccess, session: Session,
  status: CategoryStatus) -> bytes` (prepared list JSON after commit).
- `create_category(*, access: LedgerAccess, session: Session,
  data: CategoryCreate) -> bytes` (prepared item JSON after commit).
- `update_category(*, access: LedgerAccess, session: Session,
  category_id: UUID, data: CategoryPatch) -> bytes`.
- `deactivate_category(*, access: LedgerAccess, session: Session,
  category_id: UUID) -> None`, returning only after commit.
- Fixed payload-free `CategoryNotFound`, `CategoryNameConflict`,
  `SystemCategoryImmutable`, `CategoryUnavailable` domain errors. Reuse
  InsufficientLedgerRole and existing narrow database availability predicate.

- [ ] **Write pure validation/classification tests.** Cover name limits after
  trimming, whitespace-only and internal-space preservation, controls/NUL/
  surrogates, Unicode without normalization, strict scopes/integers/booleans,
  exact int32 boundaries, omitted/null/empty PATCH, immutable/unknown fields and
  accurate DTO JSON Schema. Verify strict booleans are not valid sort values.
  Name-conflict classification recognizes only 23505 plus the existing expression
  index name; unrelated integrity/programming errors stay unexpected.
- [ ] **Write real service tests.** Contexts come from real verification/membership
  lookup for service integration; pure role checks may use explicit literal
  contexts. Test full role matrix, ledger-only list/filter/order, own create,
  scoped update/deactivate, foreign ID equals missing, all system mutations
  denied, reserved fallback name, inactive-name uniqueness, case-only rename,
  no-op timestamps and supplied-field-only changes.
  Verify invalid caller Session states and active bound Connections are rejected
  untouched, with no autoflush; verify actual isolation/read-only/write mode,
  UTC/timeouts and pooled settings reset after success and error.
- [ ] **Run red:** pure `backend/tests/test_category_contracts.py`, then on a
  fresh guarded database `backend/tests/test_category_service_postgres.py`, using
  the existing frozen backend pytest command.
- [ ] **Implement the four services.** Check minimum role before SQL, reject
  invalid Session ownership, begin one transaction and establish driver-level
  characteristics before queries. Use only access.ledger_id. List orders in SQL;
  creates supply generated UUID, authorized ledger, active true/system false.
  PATCH/DELETE lock the scoped category row, check protection, and UPDATE with
  both ID and ledger predicates, not an ORM primary-key-only write. Changed fields
  alone update, with statement_timestamp; no-op returns unchanged timestamps.
  Only actual name-index conflicts map to 409; preserve other classifications.
- [ ] **Enforce the commit return boundary.** Materialize/validate a detached DTO
  and, optionally, its private JSON bytes inside the transaction. Return the
  local bytes only after transaction context exit confirms commit; never import
  or construct an HTTP response in this service. Failed/uncertain commit cannot
  reach the return. Deactivate follows the same rule for its None result.
- [ ] **Run rollback and commit-gate tests green.** Failure after INSERT/UPDATE,
  mixed PATCH unique conflict or DTO serialization error leaves no partial
  mutation. Hold commit after DTO preparation: caller has no result until
  release. Simulate failure before commit and connection failure after actual
  commit; neither returns success, and an observer can distinguish zero changes
  from a fully committed row without compensating deletion. Run focused suites,
  Ruff and mypy.
- [ ] **Commit:** `feat: add ledger-scoped category services`.

## Task 3: Expose real-auth HTTP routes with bounded streaming input

**Files:** `categories/http.py`, `main.py`, `test_category_http.py`.

**Interfaces:**

- Router exposes GET/POST collection, PATCH/DELETE item paths exactly as design
  §6; declares server-fixed viewer/editor dependencies explicitly. No Session
  dependency ahead of authorization, and no Body model that triggers framework
  parsing ahead of those dependencies.
- Capture item IDs through raw `request.path_params["category_id"]` and query
  entries through `request.query_params.multi_items()` in the authorized handler.
  Preserve duplicate query keys for explicit rejection. Do not declare a UUID
  category path parameter, constrained Path, Literal/Enum/typed Query parameter,
  or category-validation dependency that can run before access is established.
  Task 2's CategoryStatus is an internal validated service type, not an automatic
  FastAPI query validator. Explicit OpenAPI descriptions must not enable parsing.
- `MAX_CATEGORY_BODY_BYTES = 4096` and private
  `_read_category_body(request: Request) -> bytes` count stream bytes before any
  JSON/schema parsing. Its only callers are authorized POST/PATCH handlers.
- Async handlers parse safely, then dispatch synchronous services to a worker
  owning creation/use/closure of the fresh Session. Construct Response from the
  service's returned bytes only after that worker completes. GET/DELETE may use
  the same narrow pattern; no new async database stack or work queue.
- Scoped `CategoryHTTPError` and response adapter carry the fixed design §8
  envelope, no-store, appropriate status/Retry-After and no auth challenge.
  Register only this error/router in create_app; leave global auth/provisioning/
  validation behavior unchanged. Document request/response DTOs and every stated
  status in OpenAPI, including 413/415/422 and bodyless 204.

- [ ] **Write status and ordering tests.** With real locally signed tokens and
  mocked JWKS transport, verify GET 200, POST 201, PATCH 200, DELETE 204; exact
  public fields, filter behavior, expected 404/409/422/415/503/500 and no-store.
  Missing/invalid auth precedes body consumption and DB checkout; nonmembership
  and insufficient role precede category/body work. Malformed ledger has no DB
  checkout; malformed category permits only the prior membership transaction.
  Reject extra identity/role/system/timestamp fields, unknown/duplicate query
  keys and unapproved UUID forms. Keep PEI-011's existing challenges unchanged.
- [ ] **Prove raw target/query validation follows authorization.** Combine
  malformed category IDs and invalid/unknown/duplicate category query parameters
  with missing/invalid tokens, malformed auth transport, inaccessible/revoked/
  unprovisioned ledgers, and viewer mutation requests. Require the established
  400/401/404/403 outcome, never category 422, and no category-parser invocation,
  body consumption or resource checkout. After sufficient membership is proven,
  malformed category ID yields private 404 and invalid query yields fixed 422;
  only the prior membership transaction may have checked out a connection.
- [ ] **Write direct ASGI streaming tests inside the real app lifespan.** Use
  controlled receive messages and locally signed valid tokens; no auth override.
  A syntactically valid JSON object padded to 4,096 bytes succeeds; 4,097 bytes
  returns safe 413. Test one large chunk, many small chunks, UTF-8 byte counts,
  no Content-Length, understated Content-Length and early declared oversize.
  Include a later sentinel chunk whose receive would fail the test: oversize
  must stop before consuming it. Assert no category checkout or write. A separate
  bounded-reader test may inspect buffer/consumption behavior with Request alone;
  it does not replace the real-auth route test.
- [ ] **Test precedence and privacy under hostile input.** Unauthorized oversized
  requests retain 400/401/403/404 auth behavior without reading bodies. Unsupported
  compression returns 415; malformed JSON/DTO gives fixed 422 without raw input,
  nested causes or validation details. DELETE reads at most the first nonempty
  chunk and returns 422, rather than buffering an arbitrary body. Log/response
  assertions use boolean sentinel checks that do not themselves print secrets.
- [ ] **Run intended red cases:**
  `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_category_http.py -q`
  on fresh guarded PostgreSQL.
- [ ] **Implement bounded authorized parsing and route wiring.** Accept only
  raw category path/query input until authentication and ledger/minimum-role
  authorization succeed; then validate the UUID representation and query keys/
  values before opening any resource Session. Accept JSON with optional charset,
  reject unsupported Content-Encoding, and apply
  Content-Length only as an early rejection hint. For each received chunk, check
  `received + len(chunk) > 4096` before appending. Never call body()/json() first,
  copy an oversized chunk into the buffer, decompress it or drain the remainder.
  A transport-provided large chunk is outside application allocation control;
  do not claim a total ASGI-server memory bound. Preserve disconnect/cancellation
  propagation and avoid dumping exception input/cause. Resource Session starts
  only after target/query/body validation. All mutating SQL stays in its worker.
- [ ] **Prove construction as well as emission occurs after commit.** Gate
  actual service commit after DTO preparation, instrument the category HTTP
  success constructor and ASGI send, and assert no 200/201/204 Response object
  or response-start exists while held. Confirm success only after release.
  Inject failed/uncertain commit and require only the safe failure, without a
  category payload or prebuilt success; include DELETE 204. Do not settle for
  proving that a response was merely buffered until later.
- [ ] **Run focused green plus existing auth/ledger/me HTTP regressions**, Ruff
  and mypy. Verify OpenAPI production routes contain exactly the new approved
  four operations and no test probes, seed endpoint or detail route.
- [ ] **Commit:** `feat: expose bounded authenticated category API`.

## Task 4: Prove production isolation, races and sensitivity

**Files:** New category isolation/concurrency tests, small test-local reusable
helpers in `test_category_http.py`, category author guide, validation/ticket links.
Use existing `tenant_support` without adding a resource DSL or permission engine.

**Interfaces:** `tenant_scenario`, `commit_pair(shared_roles=...)`, real
`tenant_client`/`token_for`, `ledger_path`, committed role/removal helpers,
`assert_exact_ids`, `assert_no_foreign_ids`, `assert_same_private_not_found`,
`assert_insufficient_role` and cache-neutral `assert_valid_access`. Category
callers explicitly assert their own no-store success contract.

- [ ] **Write the real A/B/shared matrix.** AA/BB lists have exact expected IDs,
  fields and stable order for active/inactive/all; matching names across ledgers
  do not merge state. Own POST/PATCH/DELETE and reactivation succeed. AB/BA wrong
  ledger paths deny for all four routes. Separately, an authorized A path with
  B's category ID (and reverse) gives the same body/code/status/relevant headers
  as a nonexistent ID for PATCH/DELETE, including foreign system/inactive rows.
  An independent connection must see unchanged rows/timestamps after every denial.
- [ ] **Add literal role/freshness tests.** Viewer reads but cannot mutate;
  editor/owner perform approved ordinary writes but cannot alter system rows.
  Owner/editor elsewhere grants nothing on the target. Shared S roles alone
  govern S. Committed downgrade/upgrade/revocation affects the next request with
  the same token/client and no `/me` or wait. Unknown verified subject never
  provisions. No acceptance test manufactures LedgerAccess or overrides auth.
- [ ] **Make real POST cleanup exact.** Each test reserves an absent synthetic
  name in its own ledger before issuing POST; track returned created UUIDs.
  If the response is lost after commit, reconcile only that reserved key in the
  owned ledger after workers finish and prove creation ownership. Never adopt
  an existing conflict or foreign ledger row. Delete only recorded resource IDs
  before base-scenario teardown; ambiguous ownership/unowned references fail
  cleanup. Verify another scenario survives success and failure cleanup. Do not
  broaden the harness registry or use the older reachability cleanup fixture.
- [ ] **Write deterministic PostgreSQL races.** Gate the first production INSERT
  after execution/before commit; start the competing equivalent-name request,
  observe actual blocking via pg_blocking_pids, release within timeout, and
  require statuses 201/409 and exactly one row. With rollback leader, waiter may
  create the sole row. Same name in another ledger completes while the first is
  held. Use actual row-lock observation for same-field last-write, disjoint PATCH,
  colliding renames and deactivate/reactivate ordering. No barrier/sleep alone
  counts as evidence of SQL overlap.
- [ ] **Run the targeted matrices/races** on fresh guarded PostgreSQL:
  `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_category_isolation_postgres.py backend/tests/test_category_concurrency_postgres.py -q`.
  Assert actual timeout/rollback/error handling and independent observer state;
  release gates/remove listeners/join workers/clean in finally. Record failures
  honestly if earlier tasks already satisfy a newly added regression.
- [ ] **Prove customization survives bootstrap.** Through actual category routes,
  rename/reorder/deactivate ordinary defaults, reuse a renamed old name with a
  different scope, then call real `/me`. No default is recreated or rejected;
  no graph membership/ledger change occurs. Cover private and accepted shared/
  multiple-owned configurations. Missing-system/incompatible-system cases retain
  Task 1's exact eligibility and rollback rules. This is a `/me` compatibility
  test, not a frontend category-management feature.
- [ ] **Run disposable production-source negative controls.** Remove the actual
  list ledger predicate and require the exact A-ID assertion to catch B's data
  despite 200. Remove the scoped-target predicates from the actual mutation path
  and require foreign-ID/state-preservation failure. Disable the actual system
  guard and require protected Unclassified mutation to fail its regression.
  Additionally remove stream byte counting or allow HTTP construction before
  commit and require the corresponding clarification test to detect the defect.
  No retained mutation flags, copied unscoped implementation or auth bypass.
  Restore exact source in finally, verify restoration, then rerun green. Record
  the failed assertion and why it demonstrates the intended defect, not just a
  nonzero runner exit. Independent guards that still prevent a defect must not
  be reported as a detected mutation.
- [ ] **Write concise category guidance and actual evidence.** Document the four
  contracts, 4 KiB cap, role policy, private child-ID tests, system protection,
  lifecycle/direction/no-version semantics and the provisioning ADR. Link from
  PEI-020/start guidance. Validation contains sanitized commands/counts, exact
  baseline, mutation/restoration outcomes and limitations; no payloads/names/
  subjects/tokens/IDs/database URLs. Do not declare user acceptance yourself.
- [ ] **Run final verification below**, then commit
  `test: prove category isolation and concurrency` with docs/evidence.

## Final verification and handoff

Use the accepted local PostgreSQL workflow and frozen dependencies. These remain
separate invocations on separate fresh databases, as corrected in PEI-015:

```sh
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests -q
```

```sh
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/frontend_session_e2e.py -q
```

Require **zero required skips/xfails** for both. Do not combine the directory and
its contained explicit file into one pytest command; the pinned runner can select
only the contained file. The first command includes full PEI-011–014, changed
provisioning and category PostgreSQL regressions. The second proves actual
PEI-015 browser/API `/me` compatibility without adding category UI.

Also run:

```sh
make lint-backend
make typecheck-backend
uv lock --check
make check-frontend
pnpm --filter frontend test:e2e
git diff --check
```

Use documented synthetic frontend build config and safe artifact policy; the
browser integration rebuilds for its owned upstream, so preserve the guide's
configuration/cleanup order. No hosted Supabase or GitHub CI execution claim
unless it actually ran. Full schema/model parity and existing migration smoke
remain green; no new migration or lockfile changes should appear.

The final diff must contain only the approved API/contracts/tests, ordinary-
default compatibility amendment with preserved graph/system boundaries, and
supporting docs. Inspect the actual SQL and route dependency declarations, not
only status-test counts. No service result or HTTP success may escape a failed
commit; no denied request changes a row; no body-limit test relies on Content-
Length alone. Record any limitations instead of weakening these requirements.

The earlier provisional-plan record did not authorize execution. The user's
2026-10-04 approval and confirmed execution baseline above now authorize Tasks
1–4 only; no requirements or later-ticket scope are changed.

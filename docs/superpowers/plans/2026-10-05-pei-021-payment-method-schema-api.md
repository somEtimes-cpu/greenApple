# PEI-021 Payment Method Schema and API Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans or superpowers:subagent-driven-development task-by-task, only after explicit implementation authorization. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the approved ledger-scoped Cash/card metadata schema and four backend operations, with precise input rejection, current membership authorization and private PostgreSQL isolation proof.

**Architecture:** PEI-011/013 resolve LedgerAccess before raw payment-method ID, query or body validation. Resource services own fresh transactions and return detached results only after confirmed commit. Cash is an optional singleton per ledger, created only by an explicit authorized POST; provisioning remains unchanged.

**Tech Stack:** Existing Python 3.12+, FastAPI, Pydantic v2, SQLAlchemy 2, psycopg/PostgreSQL, Alembic, uv, pytest, Ruff and strict mypy. No dependency upgrades or infrastructure additions.

**Spec:** [Approved PEI-021 design](../specs/2026-10-05-pei-021-payment-method-schema-api-design.md), all six §15 decisions plus the two approved planning clarifications.

**Baseline/status:** Accepted `c7b52052ad031c444c9d4e8f14639c23f02511a6`. Tasks 1–4 are authorized following plan approval, with the execution clarifications below. No open product decisions and no PEI-022+ work.

## Approved execution clarifications

- Downgrade `20261005_0003` → `20260930_0002` must remove payment_methods and its owned indexes/constraints only. Compare exact schema inventories and predecessor data before/after. This destroys payment metadata: it is test/forward-correction tooling, not a recommended production rollback after payment data exists.
- The test-local INSERT witness inspects execution transiently to establish participation of the operation-specific generated UUID. Retain only minimal redacted correlation state, never raw SQL/parameters, last_four, descriptors or unnecessary ledger/user identifiers. Include this path in full-trace/JUnit privacy controls and remove listeners/spies in finally.
- The finite PAN/CVV and PAN-like input rejection boundary is not universal DLP; arbitrary text can encode secrets.

## Global Constraints

- The supported API structurally excludes PAN/CVV fields, rejects full-number last_four and forbidden/unknown metadata, and applies the merged 12-digit descriptor defense. Make no universal DLP/compliance claim and no claim that arbitrary text cannot encode secrets.
- Cash is an **optional singleton payment-method resource per ledger**, including inactive rows. Zero is valid; an inactive row is reactivated, not replaced. No required/default/system Cash, is_system field, reserved label, `/me` change, backfill, GET initialization, seed or repair.
- Only cash/card. Keep the exact approved fields: id, ledger_id, type, network, nickname, last_four, institution, active, created_at, updated_at. No subtype, notes/JSON, expiry, accounts, default selection, financial posting or UI.
- One new migration after `20260930_0002`; preserve predecessor migrations and user data. Ledger FK has no cascade. No uniqueness on card labels or metadata. The Cash partial unique index covers active and inactive rows.
- Card last_four is a required strict string full-matching `[0-9]{4}`, immutable after creation; Cash stores NULL and forbids it in requests. No trim/coercion/slicing/cast-to-fit. Type is immutable. Same card metadata may describe multiple UUID rows.
- Descriptors: strip outer whitespace, then 1–32 network / 1–100 nickname / 1–120 institution Unicode code points; reject retained Cc/Cs. Nullable, with no normalization/casefold. Reject combined Unicode Nd count >=12 across merged descriptors, excluding structured last_four. No Luhn exception.
- POST creates active rows; Cash accepts type/nickname only, Card type/last_four plus nullable descriptors. PATCH allows supplied nickname/network/institution/active only; descriptors may be null to clear, active is strict/non-null. Empty patch and unknown/immutable fields fail; Cash rejects network/institution even null after scoped resolution.
- Viewer lists; editor/owner write. Real verified subject and fresh ledger membership only. No cached role, injected HTTP LedgerAccess, authority fields, auth dependency override or permission inference from metadata.
- GET/POST collection and PATCH/DELETE item only. DELETE deactivates; no hard delete. GET status=active(default)/inactive/all. Stable order: active DESC, cash before card, lower(coalesce(nickname, network, type)), last_four ASC NULLS LAST, UUID ASC. No pagination/version/ETag/deduplication or automatic mutation replay.
- Raw Request ID/query/body validation follows authorization. POST/PATCH cap: 4,096 received bytes, counted before append; 4,097 fails without draining the remainder. Reject duplicate JSON keys and query keys. All matched operation responses use no-store and fixed §9 errors.
- Fresh clean resource Session, separate from auth; READ COMMITTED, READ ONLY list / READ WRITE mutations, UTC, local lock 5s / statement 10s before queries. Scoped FOR UPDATE on item mutations, both ID and ledger on UPDATE. Only actual changes advance statement_timestamp().
- Prepared DTO/private bytes may exist before commit; service return, HTTP success construction and emission must follow confirmed commit. Failure/uncertainty exposes no prepared success and triggers neither automatic replay nor compensating delete.
- Preserve PEI-012/020 topology, category fallback, metadata and `/me` behavior; PEI-015 frontend/session and PEI-013 freshness/in-flight semantics remain unchanged. No production audit table/outbox or shared repository/policy framework.
- PostgreSQL acceptance uses guarded fresh owned `pei_*_test` databases, real local signing and mocked JWKS, zero required skips/xfails, explicit commits, bounded gates/observers and exact cleanup. Privacy controls cover actual HTTP caller frames as well as helper failures.

## Review Focus

1. Nullable SQL CHECK expressions and CHAR padding/casts must not allow a card without exact digits or a full-number request to be silently truncated (Tasks 1, 3).
2. Inactive Cash still occupies the singleton; migration, `/me` and GET must not manufacture or replace it (Tasks 1–4).
3. Disjoint concurrent PATCH requests must validate the latest merged descriptors, not each input separately against stale state (Tasks 2, 4).
4. A wrong 201 UUID for a same-ledger card with identical metadata must never authorize cleanup of that unrelated row (Tasks 3–4).
5. A denied-write assertion failure must not reveal IDs, last four, labels or rejected inputs through the actual HTTP caller's locals or a privacy scanner's own failure (Tasks 3–4).

## File map

| File | Responsibility |
|---|---|
| Create `backend/app/models/payment_method.py`; modify `backend/app/models/__init__.py` | Typed PaymentMethod and model registration. |
| Create `backend/alembic/versions/20261005_0003_payment_methods.py` | Empty-table/index migration; down_revision `20260930_0002`, no backfill. |
| Create `backend/app/payment_methods/contracts.py` | Strict input/output DTOs, descriptor validation and shared merged-digit rule. |
| Create `backend/app/payment_methods/service.py` | Four LedgerAccess-required operations; scoped SQL, explicit transaction/commit boundary and fixed domain errors. |
| Create `backend/app/payment_methods/http.py`; modify `backend/app/main.py` | Four authorized routes, bounded JSON parsing, safe errors/OpenAPI and post-commit responses. |
| Create `backend/tests/test_payment_method_models.py`, `test_payment_method_schema_postgres.py`, `test_payment_method_contracts.py` | Portable shape, authoritative constraints/migration compatibility and pure validation. |
| Modify `backend/tests/test_migrations.py`, `test_identity_postgres.py` | Update exact table/head expectations for the additive revision; retain all predecessor assertions. |
| Create `backend/tests/payment_method_support.py` | Small resource-local committed row/receipt/witness and private assertion support; no base-harness expansion. |
| Create `backend/tests/test_payment_method_service_postgres.py`, `test_payment_method_http.py`, `test_payment_method_support.py` | Services, real HTTP, boundary/cleanup trust tests. |
| Create `backend/tests/test_payment_method_isolation_postgres.py`, `test_payment_method_concurrency_postgres.py`, `test_payment_method_privacy.py` | Resource isolation/freshness, actual overlap and sensitive failure controls. |
| Modify `backend/tests/test_ledger_access_http.py` | Exact production route inventory admits only the two approved new paths/four methods. |
| Create `docs/adr/0006-pei-021-ledger-payment-methods.md`; modify `docs/adr/README.md`, `DESIGN.md` §19.2 | Record approved ownership clarification and Cash/card policies; change only suggested user_id to ledger_id with ADR reference. |
| Create `docs/testing/payment-methods.md`, `docs/validation/pei-021.md`; modify `CODEX_START_HERE.md`, PEI-021 in `IMPLEMENTATION_PLAN.md` | Short author guide, links and actual sanitized execution evidence. |

No changes to production provisioning/auth/category logic, frontend, shared DB
error classification, tenant_support ownership, schema framework or dependencies.
`conftest.py` guards/older reachability cleanup must not be expanded for methods.
Any additional exact route/head assertion discovered should be updated narrowly,
never relaxed to accept arbitrary extra routes/tables.

## Execution conditions

Only after explicit implementation authorization: read repository authority and
the approved design, confirm the accepted SHA is the source baseline, and preserve
these documents. Reconcile any intervening changes before execution; do not fold
unrelated work into this ticket. All commands/commits below are future instructions.

Each PostgreSQL invocation requires a fresh empty guarded test database. Preserve
URL, empty-schema, migration and exact database-creation ownership protections;
do not clear a populated target to make a test pass. The existing session fixture
owns migration setup/teardown; individual scenarios own only their synthetic rows.
Populated-upgrade checks use a separately owned disposable database so they cannot
downgrade or replace a session fixture's active schema.

Use the frozen backend command:
`uv run --frozen --package personal-expense-intelligence-backend pytest` followed
by the listed files and `-q`. Red must reflect the intended missing behavior, not
missing PostgreSQL, skipped acceptance, fixture/import-environment or tool errors.
Use named tests with fixed diagnostic strings; never synthetic PANs/IDs as pytest
parameter IDs. Run task-specific checks and backend lint/types, then the final
regression set. Record tests already green honestly rather than inventing red.

## Task 1: Add the schema and strict metadata contracts

**Files:** Model/registration, migration, schema/model/contracts tests and existing
migration/head assertions; `payment_methods/contracts.py`; ownership ADR/index and
the narrow DESIGN §19.2 clarification from the file map.

**Interfaces:**

- PaymentMethod fields/types/defaults exactly as design §4; UUID generated by the
  application, CHAR(4) nullable physically, card-required/Cash-null conditionally.
- Migration revision `20261005_0003`, predecessor `20260930_0002`.
- Named checks `ck_payment_methods_type`, `ck_payment_methods_type_metadata`, and
  `ck_payment_methods_<network|nickname|institution>_nonblank_length`.
  The type/metadata check uses explicit last_four IS NOT NULL, length=4 and nested
  replacement of only ASCII 0–9 leaving empty text. Do not use a regex requiring
  an unsupported SQLite function or a nullable CHECK branch that passes UNKNOWN.
- `ix_payment_methods_ledger_id`; unique `ux_payment_methods_ledger_cash` with
  type='cash' for both PostgreSQL and SQLite predicates, no active condition.
- `PaymentMethodStatus = Literal["active", "inactive", "all"]` (internal parsed
  type); CashCreate and CardCreate as design §7, discriminated by required type.
- `PaymentMethodCreate` discriminated union; `PaymentMethodPatch` uses explicit
  supplied-field tracking, not truthiness/default values. Optional null descriptor
  means clear, optional non-null active means set. No implicit type conversion.
- `validate_descriptors(*, nickname: str | None, network: str | None,
  institution: str | None) -> None` counts Nd across already normalized supplied/
  merged values; raises fixed payload-free `DescriptorLimitExceeded(ValueError)`
  at >=12. Exclude last_four. DTO validation converts that exception to its normal
  validation failure; the service catches only this expected descriptor failure
  around merged-input validation, not arbitrary ValueError from SQL/serialization.
- Frozen `PaymentMethodResponse` and `PaymentMethodListResponse` contain only the
  approved nine public fields / payment_methods list, with UTC timestamps and
  Cash/card invariant validation. Sensitive DTO representations are redacted;
  response serialization still includes the approved metadata for authorized users.

- [ ] **Write schema tests.** `test_cash_optional_singleton_including_inactive`
  permits zero, one active/inactive row and a Cash row in a different ledger;
  duplicate same-ledger Cash fails the named unique index. Test card NULL/malformed
  digits, Cash card metadata, unknown type, missing ledger FK, text blank/width,
  booleans/defaults and aware timestamps. `test_identical_cards_are_distinct_rows`
  inserts duplicate metadata in one ledger without conflict. Test CHAR padding
  and ASCII-only behavior directly; preserve leading zeros.
- [ ] **Write migration compatibility tests.** Empty-base upgrade/downgrade and
  model parity include the new model. On a separate disposable DB, apply the
  predecessor, commit synthetic user/ledger/membership/category rows, upgrade and
  compare exact retained state; assert zero payment rows and no Cash backfill.
  Test downgrade to predecessor on disposable data without removing its tables.
  Explicitly document that dropping populated payment metadata is not a safe
  operational rollback. Preserve existing suspicious-target/migration guards.
- [ ] **Write pure contract tests.** Assert strict four ASCII digits with no trim,
  coercion or suffix extraction; include null, bool/numeric, newline, Unicode Nd,
  separators and full-number sentinels. Cover descriptors' trim/length/Cc/Cs,
  null versus empty, unknown aliases/authority/PAN/CVV fields including nulls,
  card/Cash create shapes, empty/immutable PATCH, strict active and response shape.
  `test_descriptor_guard_counts_merged_unicode_decimal_digits` pins 11 allowed,
  12 rejected, separators/letters ignored for count, fields combined, no Luhn
  exception, no transformed storage and no inclusion of structured last_four.
  Validate nullable JSON Schema and redacted repr without printing payloads.
- [ ] **Run red** on `test_payment_method_models.py`,
  `test_payment_method_contracts.py`, `test_payment_method_schema_postgres.py`
  and `test_migrations.py` with the command above and a fresh database.
- [ ] **Implement only persistence/contracts.** Add the table/indexes/checks and
  register the model; add strict DTOs and the single descriptor-count rule used
  by both create validation and future locked PATCH. No route, Cash initializer,
  transaction table or generic financial-account abstraction. Update exact head
  expectations rather than freezing old global parity at two migrations.
- [ ] **Record the approved ADR and narrow ownership clarification.** Explicitly
  describe optional singleton Cash, no initialization/backfill/repair, immutable
  card type/last four, duplicate metadata allowed, and finite input-defense claims.
  Do not alter historical validation or introduce additional user ownership.
- [ ] **Run green** for the Task 1 files plus `test_identity_postgres.py` and
  `test_categories_postgres.py`; require authoritative PostgreSQL constraints and
  model/migration parity as well as SQLite smoke. Run Ruff/mypy.
- [ ] **Commit:** `feat: add ledger-scoped payment method schema and contracts`.

## Task 2: Implement scoped transactional services

**Files:** `payment_methods/service.py`, `test_payment_method_service_postgres.py`;
initial small direct-row/private-snapshot utilities in `payment_method_support.py`.

**Interfaces:** Keyword-only:

- `list_payment_methods(access: LedgerAccess, session: Session,
  status: PaymentMethodStatus) -> bytes`.
- `create_payment_method(access: LedgerAccess, session: Session,
  data: PaymentMethodCreate) -> bytes`.
- `update_payment_method(access: LedgerAccess, session: Session,
  payment_method_id: UUID, data: PaymentMethodPatch) -> bytes`.
- `deactivate_payment_method(access: LedgerAccess, session: Session,
  payment_method_id: UUID) -> None`.
- Fixed payload-free domain errors: PaymentMethodNotFound,
  PaymentMethodCashConflict, InvalidPaymentMethodRequest (Cash-field/merged-value
  rejection, including the narrowly caught DescriptorLimitExceeded),
  PaymentMethodUnavailable. Preserve InsufficientLedgerRole.
- Resource-local `commit_method(...) -> UUID` commits direct synthetic setup and
  records only its inserted key after confirmed commit. Use scenario-owned ledgers;
  no hidden writes in read/assertion helpers or shared base-harness registration.
  Redacted snapshots preserve complete row equality, including sensitive columns.

- [ ] **Write real service tests.** Resolve access through actual verifier and
  membership lookup for integration tests. Cover viewer/editor/owner, all filters
  and exact ordering/ties, ordinary Cash/card CRUD/deactivation/reactivation,
  duplicate cards, immutable fields and same-ledger/foreign/missing targets.
  `test_inactive_cash_conflicts_until_explicit_reactivation` proves same UUID
  survives and POST neither replaces nor activates it. A card nicknamed Cash has
  no special behavior; renamed Cash retains singleton semantics.
- [ ] **Write merged-state and lifecycle tests.** Explicit null clears each card
  descriptor, omission preserves it, active cannot be null. Cash network/
  institution keys including null fail only after scoped target lookup. A foreign
  target returns 404 even with a row-dependent invalid Cash patch. Combined digit
  overflow returns InvalidPaymentMethodRequest and leaves all fields unchanged.
  Changed fields alone advance updated_at; no-op PATCH/repeated DELETE do not.
- [ ] **Write ownership/transaction/error tests.** Reject dirty/new/deleted/active/
  failed Sessions and active bound Connections without caller flush/commit/rollback.
  Observe actual READ COMMITTED/READ ONLY or READ WRITE, UTC, local 5s/10s settings
  before queries and reset on pooled reuse. Only 23505 plus the Cash index maps
  to conflict; unexpected integrity/SQL defects remain unexpected, narrow existing
  availability failures become PaymentMethodUnavailable. No generic SQL-to-503.
- [ ] **Run red** on `test_payment_method_service_postgres.py` in a fresh DB.
- [ ] **Implement four services.** Check explicit viewer/editor at entry; use only
  access.ledger_id. Scope list and target SQL, and retain both ID/ledger predicates
  on UPDATE. List uses the literal approved ordering. POST always sets active=true,
  generates UUID server-side and relies on the Cash unique index, not a preceding
  existence query. Lock only the scoped method row for PATCH/DELETE. Merge current
  values under lock, validate Cash shape and the shared digit rule, update changed
  fields only. No category-helper imports, whole-ledger lock or permission cache.
- [ ] **Enforce result ownership.** Build/validate detached DTO/private JSON inside
  the transaction; return only after commit context exit succeeds. No HTTP Response
  construction in services. Validation/serialization/SQL failure rolls back; an
  uncertain commit returns no success and triggers no replay/compensating delete.
- [ ] **Run rollback/commit tests green.** Inject failure after INSERT/UPDATE and
  during DTO construction. Hold commit after serialization: no caller result until
  release. Test failure before commit and lost confirmation after actual commit,
  observing zero or complete writes without misrepresenting uncertainty. Include
  DELETE's None return. Run Task 2 and contract/schema suites, Ruff and mypy.
- [ ] **Commit:** `feat: add authorized payment method services`.

## Task 3: Add bounded real-auth HTTP routes and trustworthy request support

**Files:** `payment_methods/http.py`, `main.py`, `test_payment_method_http.py`,
`test_payment_method_support.py`, `payment_method_support.py`; production route
inventory in `test_ledger_access_http.py`.

**Interfaces:**

- Router `/api/v1/ledgers/{ledger_id}/payment-methods`: GET/POST collection;
  PATCH/DELETE `/{payment_method_id}`. Explicit PEI-013 viewer/editor dependencies.
- Raw Request.path_params and duplicate-preserving query entries validated only
  in the authorized handler; no UUID converters/typed Query/Body validation ahead
  of the dependency. Internal parsed status type does not become a FastAPI input.
- `MAX_PAYMENT_METHOD_BODY_BYTES = 4096`; private authorized streaming reader and
  JSON decoder reject duplicate object keys and non-JSON numeric constants, with
  fixed 422 on malformed input. Do not attach input/cause/ValidationError output.
- PaymentMethodHTTPError maps exactly to design §9's envelopes/messages/headers.
  All responses no-store; only existing authentication errors carry challenges;
  resource 503 Retry-After 1. Main registers this router/error adapter only.
- `owned_post(...)` resource-local context manager captures a completed 201 receipt
  and independent actual creation witness before authorizing exact-ID cleanup.
  `payment_path(ledger_id, payment_method_id=None)` preserves raw malicious IDs
  for tests. Real token/client helpers come from PEI-014; no authority injection.

**Creation-witness contract:** Use an opaque operation marker local to the test
request and a scoped spy around the service module's UUID allocator, calling the
real allocator unchanged. Correlate that generated ID with observation of the
actual payment INSERT on the app engine, without consuming its RETURNING result.
The marker must remain local (ContextVar/request extension); never send it as a
header, alter production code or select authorization with it. Prove propagation
through TestClient/ASGI/worker scope and isolation between concurrent operations;
missing or ambiguous correlation fails closed, never falls back to metadata.
A witness is not commit evidence. Require the matching completed 201 UUID receipt
plus independent committed row/ledger before registering; a rolled-back allocation
or INSERT grants no ownership. Remove spies/listeners/hooks in finally after join.

- [ ] **Write HTTP status/ordering tests.** Real JWT verification/mocked JWKS:
  GET200/POST201/PATCH200/DELETE204; exact public fields/order/nulls, fixed errors
  and no-store. Combine malformed IDs, invalid/duplicate/unknown query keys,
  hostile bodies and oversize with missing/invalid/malformed auth, nonmembership,
  revoked/unknown subjects and insufficient roles. Require existing 400/401/404/
  403 before body/selector parsing or resource checkout. Malformed ledger has no
  checkout; authorized malformed child uses only prior membership then private404.
- [ ] **Write input-security/stream tests.** Full-number last_four, forbidden PAN/
  CVV/authority/nested fields and duplicate JSON keys return fixed422 with no
  resource work. Test 4,096 vs 4,097 received bytes, UTF-8 bytes, one/many chunks,
  absent/understated/huge Content-Length and an unread post-overflow sentinel.
  Require actual counting before append, not full buffering. Unsupported encoding
  gives415; DELETE stops at first nonempty chunk with422. Preserve disconnect/
  cancellation; malformed/deep JSON must fail safely without raw exception output.
- [ ] **Write receipt/witness trust tests.** A normal create cleans only its exact
  ID. Lost/corrupted outer responses can reconcile only prior receipt+witness.
  Wrong/missing/malformed 201 IDs, wrong same-ledger identical cards, foreign IDs,
  concurrent identical cards, duplicate Cash409 and uncertain500/503 cannot adopt
  another row. No response receipt or no matching INSERT witness fails closed;
  absence/metadata equality is never ownership. Preserve normalized descriptor
  comparisons without rewriting submitted requests. Prove rollback, cross-scenario
  isolation, hook removal and ordinary independent setup survive helper failures.
- [ ] **Run red** on `test_payment_method_http.py` and
  `test_payment_method_support.py` with fresh guarded PostgreSQL.
- [ ] **Implement authorized route parsing.** Read raw ID then query, bounded body,
  strict JSON/DTO, and only then dispatch a synchronous service worker owning its
  Session. Content-Length is only a hint; don't convert unbounded decimal length
  strings to int or decompress data. Fixed parse failures contain no values.
  Cash row-dependent/merged validation remains inside the service after lookup.
  Document schemas/path parameters explicitly in OpenAPI without early parsing.
- [ ] **Implement the test-local ownership support.** Keep it confined to payment
  tests, no production injection or shared generic registry. Record exact created
  keys; join work before observation/cleanup. Unknown owned candidates are left
  intact with sanitized failure, not deleted by name/last four. A fixture that
  actually created the disposable DB may drop that exact DB later; row helpers
  must never use database deletion to hide ambiguous ownership.
- [ ] **Prove post-commit HTTP success.** Gate actual commit after DTO preparation,
  instrument success constructors and ASGI send for all four operations, and assert
  no success object/start while held or failed/uncertain. Include 204. Check privacy
  of request/validation/SQL/commit failures and approved Bearer/Retry-After behavior.
- [ ] **Run focused green**, then existing auth/ledger/me/category HTTP suites plus
  support tests, Ruff/mypy. Production OpenAPI contains exactly the two added paths
  with the four methods and required ledger/item parameters; no test probes or
  initialization endpoint. Verify GET status=all never creates a payment row.
- [ ] **Commit:** `feat: expose bounded authenticated payment method API`.

## Task 4: Prove isolation, concurrency, compatibility and private failures

**Files:** Payment isolation/concurrency/privacy tests and resource-local support;
payment author guide, validation/ticket/start links. Preserve production auth,
provisioning/category code and base harness semantics.

**Interfaces:** Existing tenant_scenario/commit_pair(shared_roles=...), token_for,
tenant_client and committed role/removal helpers; payment helper exact-ID tracking
and redacted complete snapshots. Error comparisons use the existing private404/
insufficient-role assertions; successes explicitly assert this resource's no-store.
A dedicated test-only state-mismatch signal unwinds the actual HTTP work frame and
cleanup before a fresh fixed assertion is raised outside its exception handler.

- [ ] **Write the real isolation matrix.** AA/BB list/create/PATCH/deactivate/
  reactivate succeed; AB/BA ledger paths deny every operation. Separately test A
  authorized path + B active/inactive card and Cash IDs, then reverse, for PATCH/
  DELETE versus missing IDs. Compare status/code/body/relevant headers and observe
  complete unchanged state independently. Exact list IDs/metadata/filter/order
  must exclude B even with colliding descriptors and last four. Use all roles and
  S's own membership; owner/editor elsewhere grants nothing. No unapproved system
  Cash guard or card uniqueness assumption may enter assertions.
- [ ] **Write freshness/authority tests.** Same token/app after committed downgrade,
  upgrade and revocation sees fresh403/allow/404. Unknown subject stays unprovisioned.
  Forged role/user/ledger IDs in supported input channels cannot grant access;
  denied writes change no rows. Include no-resource-query proof, not just statuses.
- [ ] **Write unchanged-provisioning tests.** Real `/me` for new and established
  accepted graphs, GET of empty methods and repeated bootstrap create zero payment
  rows. Rename/deactivate Cash/card, call `/me`, and prove exact IDs/metadata/state
  survive; deleting an owned synthetic Cash directly for this test does not trigger
  repair. Keep all category/graph conflicts and non-owner rules unchanged. Preserve
  20-first-login regression; add independent observation that no payment methods
  were initialized. Cleanup only these tests' proven keys.
- [ ] **Write deterministic races.** Gate a production Cash INSERT before commit,
  observe another request's actual pg_blocking_pids wait, then require201/409 and
  one row; rollback leader allows waiter201. Other-ledger Cash progresses while
  held. Identical card POSTs yield two201/distinct IDs; use operation gates and
  observers without inventing unique-index contention that does not exist.
  Observe real row-lock waits for same-field/disjoint PATCH and deactivate/
  reactivate ordering. A first descriptor edit bringing stored digits to11 must
  make a later locked disjoint edit reaching12 return422 with no partial change.
  The rejected second edit cannot overwrite unrelated committed fields. Include
  timeout SQLSTATE/rollback and independent-row progress; bounded waits/finally.
- [ ] **Run focused matrices/races** on
  `test_payment_method_isolation_postgres.py` and
  `test_payment_method_concurrency_postgres.py`. No elapsed sleep or probable
  overlap counts; release/join/remove listeners even on assertion failure.
- [ ] **Add private failure controls before acceptance.** In actual PostgreSQL
  HTTP isolation callers, commit a mismatch immediately before the real state
  check. Preserve exact snapshot contents while redacting repr. Use the dedicated
  signal/outer boundary to unwind ID/payload-bearing caller locals; frame hiding
  and fixed exception text alone are insufficient. Test direct-helper and actual
  caller variants, PATCH/DELETE and foreign active/inactive card/Cash fixtures.
  Scan stdout/stderr/full rendered tracebacks/JUnit under long and --full-trace
  with --showlocals --verbosity=3. Include rejected-number, last-four, descriptor,
  foreign-ID and credential sentinels; exercise captured logs, malformed response,
  commit errors and failing scanner output too. Clear both pytest log buffers on
  disclosure; scanner/capture frames return fixed results before parent assertions.
  Reports/receipts are owner-only and deleted; raw child output is not forwarded.
- [ ] **Run disposable sensitivity controls.** Remove actual production list and
  targeted SELECT/UPDATE ledger predicates; weaken extra-field rejection; remove
  API last_four validation; remove merged descriptor guard; remove the DB digit
  CHECK or Cash unique index only in a disposable test schema; permit premature
  HTTP success. Each named test must fail for the intended reason. A DB CHECK
  turning an invalid API request into500 is a failure of the expected422/zero-
  checkout contract, not proof that the weakened API is safe. Disable the actual
  caller privacy boundary and require disclosure detection. No system-Cash
  control applies because no such protection is approved.
- [ ] **Verify sensitivity and restoration.** Keep each mutation isolated; restore
  exact source/digests/schema in finally and rerun green. An independent guard
  preventing the defect or a fixture failure is not claimed as detection. For
  production-list sensitivity also scan the failing artifact for foreign data,
  as accepted PEI-020 does. Preserve test-DB creation/drop ownership, never FORCE
  or drop a preexisting database. No retained weak paths/test flags.
- [ ] **Write the short guide and actual evidence.** Document API/roles/nulls,
  active filtering, Cash as optional singleton, no initialization or repair,
  immutable digits/type, finite PAN/CVV defenses, no hard delete/replay, receipt+
  witness cleanup and mandatory child-ID/private-failure proof. Link ADR/start/
  ticket and exact predecessor. Evidence records real commands/counts, actual
  mutations/restoration and limitations; no tokens, labels, numbers, IDs, URLs or
  private snapshots. Do not assert user acceptance or generic DLP compliance.
- [ ] **Run final verification below**, then commit
  `test: prove payment method isolation and privacy` with guide/evidence.

## Final verification and handoff

Run on separate freshly owned guarded PostgreSQL databases:

```sh
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests -q
```

```sh
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/frontend_session_e2e.py -q
```

Both require zero required skips/xfails. Do not combine the directory and contained
explicit file in one invocation; the accepted runner can select only the latter.
The full suite must include new migrations/constraints plus PEI-011–020 regressions.
The browser/backend run proves existing login→bearer→`/me` compatibility, not a
payment UI or live Supabase validation. Follow the frontend guide's synthetic
build setup and artifact cleanup; no frontend implementation is authorized.

Also run:

```sh
make lint-backend
make typecheck-backend
uv lock --check
git diff --check
```

Inspect the whole diff from accepted c7b5205: one additive payment table/migration,
approved contracts/services/routes/tests and supporting docs only. Verify no
backfill/seeder/provisioning edit, auth/category logic change, dependency upgrade,
frontend/UI or PEI-022+ code. Ordinary list/POST/PATCH/DELETE must never initialize
Cash except the explicit Cash POST. No reserved/default/system behavior, no label
uniqueness, no mutation replay, no automatic repair, and no broad SQL-error503.

Coverage: design §§1–6 → Task1/2 plus compatibility tests; §§7–9 → Task3;
§10 → Tasks2/3; §11 → Task4; §§12–13 → all acceptance tasks, especially actual
production scoping and HTTP caller privacy; §14 → Task4/final checks; approved §15
and both clarifications → Global Constraints, ADR, tests and guide. All five
Review Focus cases have explicit verification above.

Completion report must distinguish executed proof from inherited evidence or
unrun environments, record exact resulting SHA and sanitized counts, and stop
at PEI-021. This document authorizes no execution; implementation awaits the
user's approval of this plan and explicit instruction to proceed.

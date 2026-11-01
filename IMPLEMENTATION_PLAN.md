# IMPLEMENTATION_PLAN.md

# V1 Implementation Plan & Codex Tickets

Execute in order unless an ADR explicitly changes sequencing.

Each ticket must include tests and should be a reviewable commit/PR-sized unit.

---

# Milestone 0 — Repository Foundation

## PEI-001 Initialize monorepo

Create:
- frontend Next.js/TypeScript app;
- backend Python/FastAPI package;
- root documentation;
- Docker Compose skeleton;
- root Makefile/task runner if desired.

Acceptance:
- frontend boots;
- backend `/health/live` responds;
- repository lint scripts exist.

## PEI-002 Configure backend tooling

Add:
- `uv`;
- Pydantic v2;
- SQLAlchemy 2;
- Alembic;
- psycopg;
- pytest;
- Ruff;
- mypy/pyright.

Acceptance:
- lint/type/test commands pass on empty baseline.

## PEI-003 Configure frontend tooling

Add:
- pnpm;
- TypeScript strict;
- Tailwind;
- Vitest;
- Playwright.

Acceptance:
- build, lint, typecheck, unit test commands pass.

## PEI-004 Docker Compose infrastructure

Add:
- PostgreSQL;
- Redis;
- MinIO;
- health checks;
- persistent volumes.

Acceptance:
- clean machine can start infrastructure with one documented command.

## PEI-005 GitHub CI

Run:
- backend lint/type/tests;
- frontend lint/type/tests;
- build;
- no live AI API calls.

---

# Milestone 1 — Authentication & Tenancy

## PEI-010 User/Ledger/Membership schema

Implement:
- users;
- ledgers;
- ledger_memberships;
- migration.

Acceptance:
- model tests;
- role constraint;
- unique membership.

## PEI-011 External JWT verifier

Implement OIDC/JWT verifier abstraction and Supabase Auth provider.

Acceptance:
- valid test token accepted;
- invalid issuer/audience/expiry rejected;
- auth subject extracted.

## PEI-012 `/me` provisioning

Approved [design](docs/specs/2026-09-30-pei-012-me-provisioning-design.md)
and [implementation plan](docs/plans/2026-09-30-pei-012-me-provisioning.md).
The category sequencing exception and audit-table deferral are recorded in
[ADR 0002](docs/adr/0002-pei-012-provisioning-scope.md). Implementation is authorized;
PEI-013+ remains out of scope.

On first login:
- create local user;
- create Personal ledger;
- create owner membership;
- seed categories.

Acceptance:
- repeated call idempotent;
- one default ledger only.

## PEI-013 Ledger authorization dependency

Implement the approved reusable ledger access boundary; no product endpoints,
migrations, membership management or PEI-014+ work. The accepted artifacts are
[design](docs/specs/2026-09-30-pei-013-ledger-authorization-design.md),
[implementation plan](docs/plans/2026-09-30-pei-013-ledger-authorization.md)
and [ADR 0003](docs/adr/0003-pei-013-authorization-diagnostics.md).

Acceptance:
- owner accepted;
- unrelated user denied.
- explicit viewer/editor/owner requirements enforced at HTTP and core boundaries;
- fresh committed membership state, read-only transaction completion and
  non-revealing errors verified against PostgreSQL;
- later services require context, enforce their own minimum role and scope queries.

Implementation and required validation are complete. Measured acceptance is in
[PEI-013 validation](docs/validation/pei-013.md). Stop after this ticket.

## PEI-014 Cross-tenant security test harness

Create reusable, scenario-owned User A/Ledger A and User B/Ledger B fixtures,
optional shared-ledger roles, real-JWT HTTP helpers and exact response/ID checks.
Direct committed setup is the default; real `/me` setup is explicitly opt-in.
This ticket changes tests and documentation only.

Acceptance:
- exact creation-key cleanup preserves borrowed/unrelated data and fails closed
  on unexpected unowned references;
- real verification/membership tests cover private A/B denials, literal roles,
  same-token committed freshness and test-local SQL-scoping sensitivity;
- UUID-like whole JSON scalars are normalized without arbitrary substring scans;
- generic success assertions are cache-neutral; probe/error policies remain explicit;
- every later resource supplies the applicable [design §10 isolation proofs](docs/specs/2026-10-01-pei-014-cross-tenant-authorization-test-harness-design.md#10-required-pattern-for-every-future-resource-ticket),
  including foreign child IDs under an authorized ledger and denied side effects;
- authoritative PostgreSQL acceptance has zero required skips, with lint/type checks.

Implemented and validated on 2026-10-01 against accepted PEI-013. Review corrections
are validated and awaiting renewed acceptance. Artifacts:
[design](docs/specs/2026-10-01-pei-014-cross-tenant-authorization-test-harness-design.md),
[completed plan](docs/plans/2026-10-01-pei-014-cross-tenant-authorization-test-harness.md),
[author guide](docs/testing/tenant-isolation.md), and
[validation](docs/validation/pei-014.md). This is not isolation proof for future
product APIs. No production, schema, configuration or PEI-015+ work is included.

## PEI-015 Frontend login/session

Implement login page/provider integration and authenticated app shell.

Acceptance:
- logged-out user cannot access application pages;
- logged-in user sees personal ledger.

Implemented and locally validated on 2026-10-03 against accepted PEI-014;
independent review and its regression-tested corrections are complete, awaiting
user acceptance. Subsequent acceptance-review corrections cover competing
cross-tab logout writes and asynchronous browser-artifact privacy, with renewed
PostgreSQL/browser acceptance recorded below. Artifacts:
[design](docs/specs/2026-10-02-pei-015-frontend-login-session-design.md),
[implementation plan](docs/plans/2026-10-02-pei-015-frontend-login-session.md),
[session author guide](docs/testing/frontend-auth.md),
[storage ADR](docs/adr/0004-pei-015-browser-session-storage.md), and
[sanitized validation](docs/validation/pei-015.md). PostgreSQL/browser acceptance
is mandatory; hosted-provider validation remains explicitly outstanding. No
backend production changes, financial APIs/UI or PEI-016+ work are included.

---

# Milestone 2 — Manual Financial Journal

## PEI-020 Category schema/API

Implement category CRUD/deactivation.

Acceptance:
- seeded categories visible;
- historical referenced category cannot be destructively removed.

PEI-020 Tasks 1–4 implemented and locally validated on 2026-10-04 against the
user-confirmed accepted PEI-015 commit `8342518fe1ec5e937335a19ebd7da8f99fcc98a3`;
user acceptance is not asserted. Four backend routes provide list/create/patch/
deactivation only, with real JWT/current membership, scoped PostgreSQL operations,
bounded authorized parsing and confirmed-commit success. Existing models,
migration head, dependencies, frontend and auth policies are unchanged.
Artifacts: [approved design](docs/specs/2026-10-04-pei-020-category-schema-api-design.md),
[implementation plan](docs/plans/2026-10-04-pei-020-category-schema-api.md),
[category boundary guide](docs/testing/categories.md),
[customization ADR](docs/adr/0005-pei-020-customizable-defaults.md), and
[sanitized validation](docs/validation/pei-020.md).
No later ticket or category frontend is included.

## PEI-021 Payment method schema/API

Implement Cash + cards metadata.

Acceptance:
- last-four validated;
- full PAN not accepted/stored.

Tasks 1–4 are authorized against accepted PEI-020 `c7b5205`. Cash/card metadata
is ledger-scoped; Cash is an optional singleton including inactive rows, created
only by explicit POST. No provisioning/default/repair or frontend expansion.
See the [approved design](docs/specs/2026-10-05-pei-021-payment-method-schema-api-design.md),
[execution plan](docs/plans/2026-10-05-pei-021-payment-method-schema-api.md),
[boundary guide](docs/testing/payment-methods.md),
[ADR-0006](docs/adr/0006-pei-021-ledger-payment-methods.md), and
[sanitized validation](docs/validation/pei-021.md). The supported contracts exclude
PAN/CVV and specified PAN-like inputs; this is not universal DLP. Destructive
payment downgrade is test/forward-correction tooling, not recommended operational
rollback once data exists. No PEI-022+ work is authorized.

## PEI-022 Transaction schema

Implement transaction table/enums.

Implementation authorized against exact accepted PEI-021
`2fd1d522afdfedd1ef7e2334b11473c9e1c080f8`; isolated branch, unaccepted correction
excluded. Schema-only execution follows the [approved design](docs/specs/2026-10-06-pei-022-transaction-schema-design.md)
and [plan](docs/plans/2026-10-06-pei-022-transaction-schema.md).
See [ADR-0007](docs/adr/0007-pei-022-transaction-schema.md) and
[author guide](docs/testing/transactions.md). Implementation is validated; see
[sanitized evidence](docs/validation/pei-022.md). Independent review and user
acceptance remain required; no PEI-023+ work has begun.

Acceptance:
- Decimal money;
- transfer kind available;
- void status.

## PEI-023 Transaction allocation schema

Implement allocation model/service.

Implementation authorized on accepted PEI-022 `10c5c1c`; validation and independent
review evidence are recorded in [PEI-023 validation](docs/validation/pei-023.md).
No transaction/allocation HTTP API or PEI-024+ implementation is included.

Acceptance:
- sum must exactly equal transaction amount;
- foreign-ledger category rejected.

## PEI-024 Transaction CRUD API

Create/list/detail/edit/void.

Implementation prepared from exact accepted PEI-023
`f9ab5669e89028259b87a8402bc63e0cfef4ba7f`; candidate validation and independent-review
status are recorded in [PEI-024 validation](docs/validation/pei-024.md), not user
acceptance. Read [ADR-0009](docs/adr/0009-pei-024-transaction-api-audit.md) and the
[aggregate API author guide](docs/testing/transaction-api.md). Parent, full
allocations and required durable audit share one acknowledged resource commit.
No transaction/allocation UI or PEI-025+ implementation is included.

Acceptance:
- pagination;
- ledger scoped;
- cross-ledger access tests.

## PEI-025 Manual transaction UI

Visual refresh reference: [approved neutral and pastel direction](docs/design/2026-10-16-approved-visual-direction.md).

Mobile-friendly form supporting:
- expense/income;
- amount/date;
- merchant/source;
- payment method;
- allocations;
- notes.

Acceptance:
- can replace basic spreadsheet manual entry.

## PEI-026 Transaction history UI

Status: **IMPLEMENTED**; automated checks and independent reviews passed. See
[PEI-026 validation](docs/validation/pei-026.md). **Human functional acceptance: NOT RUN.**

Use the same [approved visual direction](docs/design/2026-10-16-approved-visual-direction.md) for responsive history.

Mobile list + desktop table.

Acceptance:
- filters for date/direction/category;
- responsive.

## PEI-027 Monthly basic report

[Written design](docs/specs/2026-10-16-pei-027-monthly-report-design.md) and
[implementation plan](docs/plans/2026-10-16-pei-027-monthly-report.md) human-approved.
Implemented and automated validation recorded in [PEI-027 validation](docs/validation/pei-027.md).
Human functional acceptance: NOT RUN; automated validation does not establish ticket acceptance.

Return/display:
- inflows;
- outflows;
- net;
- category totals.

Acceptance:
- deterministic backend tests.

## PEI-028 Monthly targets

[Written design](docs/specs/2026-10-16-pei-028-monthly-targets-design.md)
and [staging ADR-0011](docs/adr/0011-pei-028-target-only-staging.md) accepted for planning.
[Written implementation plan](docs/plans/2026-10-16-pei-028-monthly-targets.md)
explicitly approved by the human (“Approved”) at
`74a660b451eedaf12c2c6df1ee13b2ccf161f117`.
Backend persistence/HTTP and the remaining frontend reference workflow are implemented.
Task 06 local target backend tests and frontend unit/lint/type checks passed;
see [validation](docs/validation/pei-028.md) for counts and build results.
The mobile/desktop Playwright spec is written; execution is assigned to the supervisor.
Save optional ledger/month/currency reference targets with neutral wording.
The human deferred target-versus-actual/difference until adjusted personal spending
exists; those eventual requirements remain, not zero-valued placeholders.
Future partial/advance reimbursement rules need design before comparisons.
Human functional acceptance: NOT RUN; milestone acceptance remains separate.

---

# Milestone 3 — Evidence

## PEI-030 Evidence bundle/file schema

Implement tables/migrations.

Status: done (2026-10-18); focused PostgreSQL validation and independent
security/code review passed. Full-suite sandbox limitations are recorded in
[PEI-030 validation](docs/validation/pei-030.md). See the
[schema design](docs/specs/2026-10-18-pei-030-evidence-schema-design.md).

Acceptance:
- ledger scoped;
- file order preserved.

## PEI-031 Private storage adapter

Implement S3-compatible `EvidenceStorage`.

Status: done (2026-10-18); private S3 adapter, fake and settings implemented.
Real Docker MinIO and security regression checks passed; independent review
findings fixed. Backend results and sandbox exclusions are recorded in
[PEI-031 validation](docs/validation/pei-031.md). See the
[storage design/plan](docs/specs/2026-10-18-pei-031-storage-adapter-design.md).

Acceptance:
- MinIO works locally;
- no permanent public URL.

## PEI-032 Upload endpoint

Implement multi-file multipart upload.

Status: done (2026-10-18); bounded multipart upload, server MIME/decoder validation,
private originals and atomic metadata/audit with failure compensation implemented.
Focused PostgreSQL/MinIO checks and independent security review passed.
See [PEI-032 validation](docs/validation/pei-032.md) for results and limits.

Acceptance:
- size/type/file-count limits;
- MIME validation;
- cross-ledger denied.

## PEI-033 Image preprocessing

Status: done (2026-10-18); isolated, color-preserving derivatives and verified,
audited original retirement implemented as a callable PEI-040 stage.
305 focused tests passed with PostgreSQL/MinIO; independent security review
findings fixed. See [PEI-033 validation](docs/validation/pei-033.md) for limits.

Implement:
- orientation;
- safe crop;
- archival derivative;
- processing derivative;
- thumbnail;
- EXIF stripping.

Acceptance:
- original deleted only after derivative verification;
- color preserved when required.

## PEI-034 Evidence viewer

Status: done (2026-10-18); scoped metadata and authorized image streams, interim
inline preprocessing and minimal Evidence upload/view UI implemented. Backend
and frontend automated gates and independent security review passed; supervisor
desktop/mobile Playwright execution remains per HANDOFF sandbox policy.
See [PEI-034 validation](docs/validation/pei-034.md) and [ADR-0013](docs/adr/0013-pei-034-interim-inline-preprocessing-and-evidence-screen.md).

Show thumbnails/full authorized image.

Acceptance:
- signed URL/stream authorization;
- user B cannot view user A image.

## PEI-035 Multi-image reorder

Status: done (2026-10-18); editor+ atomic scoped reorder and accessible thumbnail
moves implemented. Backend/frontend gates and independent security review passed;
supervisor desktop/mobile Playwright execution remains per HANDOFF sandbox policy.
See [PEI-035 validation](docs/validation/pei-035.md) for results and limits.

Allow reorder before processing.

Acceptance:
- persisted `file_order`.

## PEI-036 Evidence attached to manual transaction

Status: done (2026-10-18); same-ledger links, idempotent attach/detach and shared
transaction evidence UI implemented. Backend/frontend gates and independent review
passed; supervisor desktop/mobile Playwright execution remains per HANDOFF policy.
See [PEI-036 validation](docs/validation/pei-036.md) and [ADR-0014](docs/adr/0014-pei-036-transaction-evidence-link.md).

Allow an EvidenceBundle to support an existing transaction.

Acceptance:
- transaction detail displays evidence.

---

# Milestone 4 — Processing Infrastructure

## PEI-040 Redis/RQ worker

Create background worker image/process.

Status: done (2026-10-18); Redis burst-job/retry/failure, focused backend and
frontend validation and independent security/code review passed. Browser execution
and image-build sandbox limits: [PEI-040 validation](docs/validation/pei-040.md).
[ADR-0015](docs/adr/0015-pei-040-rq-worker.md) supersedes interim inline processing.

Acceptance:
- queued test job executes;
- retry/failure visible.

## PEI-041 Evidence processing state machine

Implement statuses and idempotent transitions.

Status: done (2026-10-18); explicit transitions, run-fenced idempotent processing,
tenant recovery, and retry UI implemented. Focused backend/frontend validation and
independent security review passed; browser/build supervisor steps remain in
[PEI-041 validation](docs/validation/pei-041.md).
[ADR-0016](docs/adr/0016-pei-041-evidence-state-machine.md) records D1–D6.

Acceptance:
- duplicate process call does not create duplicate transaction.

## PEI-042 OCR provider interface

Create typed provider protocol + mock provider.

Status: done (2026-10-18); strict extraction contracts, offline fixture provider,
independent stage and startup selection implemented. Focused tests, evidence
regressions and independent review passed. See [validation](docs/validation/pei-042.md).

Acceptance:
- fixture extraction passes without external API.

## PEI-043 Document extraction persistence

Store raw/normalized objective extraction.

Status: done (2026-10-18); versioned raw/canonical extraction, tenant/run-fenced
worker persistence and crash recovery implemented. PostgreSQL/evidence regressions,
frontend checks and independent security/quality review passed. See
[validation](docs/validation/pei-043.md) and [ADR-0017](docs/adr/0017-pei-043-extraction-persistence.md).

Acceptance:
- version/provider metadata retained.

## PEI-044 Multi-image overlap representation

Implement provenance/data structures for overlapping pages/items.

Status: done (2026-10-19); typed item provenance and conservative application overlap
resolution implemented, with version-2 raw/resolved output and unchanged version-1
reads. Focused tests, PostgreSQL/Redis OCR/extraction/evidence regressions and
independent security/quality review passed. See [validation](docs/validation/pei-044.md)
and [ADR-0018](docs/adr/0018-pei-044-overlap-representation.md).

Acceptance:
- fixture does not double-count known overlap.

---

## PEI-045 Malicious-upload hardening

User-requested FULL security prerequisite: land before any real OCR vendor or PEI-05x work.
Spec/plan: [ADR-0019 — Untrusted evidence threat model](docs/adr/0019-untrusted-evidence-threat-model.md).
Status: done (2026-10-19); 470 backend regression tests, Ruff/mypy, compose validation
and independent security/quality review passed. Audit findings and sandbox-blocked
runtime checks remain in [validation](docs/validation/pei-045.md); no migrations or UI changes.

Acceptance:
- Verify existing sniffed PNG/JPEG/WebP/PDF allowlist, size/count/pixel limits,
  rlimited decoder, sanitized image derivatives, private bucket and authenticated streaming.
- D1: remove unused processing download variant; add sandbox/default-src-none CSP
  and same-origin CORP; images inline, any PDF attachment uses fixed evidence.pdf;
  HTTP tests prove original uploads cannot be requested by any variant.
- D2: tests lock OCR reads to verified processing keys and exclude originals from routes.
- D3: PDF parsing stays inside the rlimited subprocess, PDFs stay out of OCR;
  future PDF rasterization must use the same sandbox (ADR).
- D4: CI runs pinned pip-audit on frozen backend dependencies and pnpm production
  audit at high severity; fail on findings/errors; commented advisory-ignore file starts empty.
- D5: worker non-root, read-only, all capabilities dropped, no-new-privileges,
  bounded /tmp tmpfs and resources; compose validates; document residual network
  access and a separate no-network decoder container as the mitigation path.
- D6: ADR requires dedicated delimited receipt data, no semantic-model tools,
  strict schemas/business validation and application-only money arithmetic;
  adversarial text persists byte-for-byte without status/metadata effects.
- D7: failed decode/extraction logs contain only fixed codes and allowed resource
  IDs, never filenames, OCR text, amounts or object keys.
- D8: no AV now; ADR records when to revisit.
- Ruff, mypy, focused tests and PostgreSQL/Redis evidence/extraction/OCR regressions;
  independent security/quality review; ADR ≤80 lines and validation record ≤40 lines.

## PEI-046 Extraction provider implementation

Integrate Gemini 3.8 Flash behind the PEI-042 OCR provider protocol (user decision 2026-10-20).

- One thin in-app adapter using Google's official SDK (exact version, hash-locked); no router, gateway or proxy service.
- Model id is pinned configuration (dated version, never "latest"); the key comes from `.env` and is named in `.env.example` only.
- The model only transcribes objective facts (merchant, date, totals, items, currency, payment hints); it never categorizes.
- Partial evidence is valid: price tags, order/email/Venmo/Zelle screenshots, utility PDFs and refunds.
- PDF pages are rasterized to processing images inside the existing rlimited decoder sandbox (ADR-0019 D3); only verified processing images are sent; originals never are.

Acceptance:
- synthetic evaluation set covers grocery/restaurant receipts, Amazon orders, price tags, utility PDFs, email invoices, Venmo/Zelle screens and refunds; no real receipts in the repo or CI;
- provider/model/version recorded per extraction (PEI-043);
- provider errors map to fixed codes and never log receipt content;
- tests run offline against recorded/mock responses; live calls are opt-in.

---

# Milestone 5 — Semantic AI & Proposals

## PEI-050 Semantic provider interface

Create typed provider protocol.

Status: done (2026-10-19); bounded contracts, offline mock and private validation wrapper;
42 new tests; full PostgreSQL/Redis backend suite (2612) passed, Ruff/mypy and
independent review passed. See [validation](docs/validation/pei-050.md)
and [ADR-0020](docs/adr/0020-semantic-proposal-contract.md).

Acceptance:
- mock proposal validates through Pydantic.

## PEI-051 Interpretation context service

Status: done (2026-10-19); bounded, membership-checked context and minimized merchant history; 30 new PostgreSQL tests; full backend suite (2642) passed, Ruff/mypy and independent review passed. See [ADR-0021](docs/adr/0021-interpretation-context-retrieval.md) and [validation](docs/validation/pei-051.md).

Retrieve:
- categories;
- payment methods;
- merchant history;
- exact item mappings;
- open reimbursement groups.

Deferred: merchant aliases/stats, exact/similar item mappings and explicit preferences → PEI-064 (after PEI-061..063); open reimbursement groups → PEI-075 (after PEI-071).

Acceptance:
- bounded context;
- ledger scoped.

## PEI-052 Transaction proposal schema/API

Status: done (2026-10-19); private pending proposals, tenant-scoped GET, extraction-to-review pipeline and migration 0013; full backend suite (2686) and Playwright (144, desktop + mobile) passed, Ruff/mypy and self security review passed. See [spec](docs/specs/2026-10-19-pei-052-transaction-proposals-design.md) and [validation](docs/validation/pei-052.md).

Persist pending proposal separately from transaction.

Acceptance:
- malformed semantic result rejected;
- raw output retained safely.

## PEI-053 Semantic provider implementation

Integrate selected large model: Gemini 4 Argon (`gemini-4-argon`, user decision 2026-10-20), same Google key and adapter rules as PEI-046.
Personal memory stays in the application (PEI-061..065); vendor-side memory features are not used.

Acceptance:
- structured output;
- provider behind adapter;
- model id pinned in configuration;
- cost telemetry captured.
- adversarial-receipt evaluation set verifies the ADR-0019 prompt-injection contract.
- the PEI-046 synthetic set produces reviewable proposals; the evaluation harness can rerun the set against another model id for future comparisons.

## PEI-054 Deterministic proposal validator

Status: done (2026-10-19); deterministic Decimal allocation repair, active ledger/category-direction validation and review checks before publication; supervisor F1–F3 fixed, 70 focused validator tests; full backend suite (2756) passed; Ruff, strict mypy app/tests and independent security review passed. No frontend diff. See [spec](docs/specs/2026-10-19-pei-054-proposal-validator-design.md) and [validation](docs/validation/pei-054.md).

Check:
- amount/date/currency;
- allocation total;
- category IDs;
- ledger ownership;
- payment method references.

Acceptance:
- model cannot bypass rules.

## PEI-055 Proposal review UI

Show compact card; allow corrections.

Delivered as redesign ticket D4 ([spec](docs/specs/2026-10-20-frontend-redesign-design.md)).

Acceptance:
- item-level cleanup not required;
- Unclassified allowed.

## PEI-056 Accept proposal transaction

Status: done (2026-10-19); atomic reviewed acceptance with allocations/evidence/audit, proposal-keyed idempotency and rejection; migration 0014 PostgreSQL/SQLite up/down verified; 1015 original-scope and 1193 supervisor-expanded regression tests, Ruff, strict mypy and independent security review passed. No frontend contracts changed. See [spec](docs/specs/2026-10-19-pei-056-accept-proposal-design.md) and [validation](docs/validation/pei-056.md).

Atomic conversion proposal→confirmed transaction.

Acceptance:
- evidence linked;
- allocations saved;
- repeat accept idempotent.

## PEI-057 Natural-language entry

Text→proposal using semantic model.

Implementation: [design](docs/specs/2026-10-22-pei-057-text-entry-design.md),
[ADR-0024](docs/adr/0024-natural-language-proposal-grounding.md),
[validation](docs/validation/pei-057.md). FULL tier: deterministic text grounding,
authorized synchronous draft creation, existing explicit review/accept, independent
design and security/quality reviews. No schema migration or live model evaluation.

Acceptance examples:
- `paid 18 cash for lunch at Panera`;
- income entry;
- ambiguous entry remains reviewable.

## PEI-058 Decision-1 shadow evaluation

Run Microsoft-Decision-1 in shadow mode beside the interpretation step, to measure it on the user's own data (user decision 2026-10-20).

Provider (user decision 2026-10-21): the Foundry quota was refused, so use OpenRouter with account-wide Zero Data Retention, no training-permitted providers, and prompt logging off.
- One small Decisions API adapter configured by `DECISION1_ENDPOINT` (`https://openrouter.ai/api`), `DECISION1_API_KEY` and `DECISION1_MODEL` (dated pinned model id); append `/alpha/decisions` (supervisor-verified 2026-10-22).
- Another gateway must implement this protocol or receive an adapter change; it is not chat-completions.
- Gemini stays direct with Google.

- It receives only text (extracted merchant/items and the ledger's active category names), never images.
- It records its top category choice and probability per proposal.
- It never changes a proposal, its status, or what the user sees.

Acceptance:
- a stored comparison against the category the user finally accepts;
- a simple accuracy-by-confidence report;
- a Decision-1 failure or timeout never affects proposal publication;
- ledger isolation and the no-receipt-content-in-logs rules hold.

Implementation: [design](docs/specs/2026-10-22-pei-058-decision-shadow-design.md),
[ADR-0025](docs/adr/0025-decision1-shadow-evaluation.md),
[validation](docs/validation/pei-058.md). Backend only, FULL review;
additive migration 0016, independent ID-only shadow jobs and ledger-scoped operator report.
User decision 2026-10-29: typed entries send only their grounded merchant name,
else source name; missing names skip. Evidence sends only merchant/item descriptions.
Raw typed text, OCR, notes, structured prices and payment fields are excluded.

---

# Milestone 6 — Personalization

## PEI-060 Correction events

Status: done — backend recording and migration implemented; independent FULL review
closed. [Design/plan](docs/specs/2026-10-31-pei-060-correction-events-design.md)
and [validation](docs/validation/pei-060.md) include the full-suite sandbox limits
and reproduced baseline typecheck errors. No frontend or API response changes.

Record proposal/user changes.

Acceptance:
- no duplicate event spam for unchanged fields.

## PEI-060a Merchant identity and saved items

Status: done — user approved 2026-10-31; backend-only implementation and independent
FULL review complete. [Validation](docs/validation/pei-060a.md) records focused/full
results, corrected test-runtime imports and the remaining sandbox-only failures.

Foundation for PEI-061/062: ledger-scoped merchant identity, accepted proposal
items/provenance, additive migration 0018 and explicit idempotent backfill.
No frontend or API response changes; correction fields remain unchanged.
See [design/plan](docs/specs/2026-10-31-pei-060a-merchants-items-design.md)
and [ADR-0026](docs/adr/0026-ledger-scoped-merchants.md).

Acceptance: scoped conflict-safe resolution on create/accept/rename/null;
optional precise items with safe category/source references; atomic replay-safe
accept; tenant isolation; PostgreSQL/SQLite migration and backfill proofs.

## PEI-061 Merchant item mapping

Status: done — backend/frontend and independent FULL review complete; 53 new backend
cases and all non-sandbox regressions pass. Full-suite sandbox limits are documented. [Design](docs/specs/2026-11-01-pei-061-item-mappings-design.md)
and [validation](docs/validation/pei-061.md) record explicit confirmation, schema
compatibility, test results and supervisor browser verification.

Exact merchant+descriptor learned mapping.

Acceptance:
- user-confirmed correction increases confidence/observation data.

## PEI-062 Merchant category statistics

Status: done — ledger-scoped profiles computed at read time; no cache, write hooks
or migration. Independent FULL review approved; 20 profile cases / 49 focused tests
pass. Full suite: 3325 passed, 9 sandbox failures, 276 extra-database scope skips.
Ruff/mypy pass; format has two unchanged baseline failures in restored files.
See [ADR-0029](docs/adr/0029-merchant-stats-computed-at-read.md),
[design](docs/specs/2026-11-01-pei-062-merchant-stats-design.md) and
[validation](docs/validation/pei-062.md).

Implement recency-weighted statistics.

Acceptance:
- history is ledger-specific;
- recent observations receive greater weight.

## PEI-063 Explicit category preferences

Status: done — backend-only implementation and independent FULL review complete.
[Design](docs/specs/2026-11-01-pei-063-category-preferences-design.md) and
[validation](docs/validation/pei-063.md): 453 focused checks pass; final full suite
3362 passed, 9 sandbox process-inspection failures, 276 assigned-resource skips.
Explicit/learned rules, deterministic override and legacy HTTP compatibility covered;
live evaluation and git writes remain supervisor-owned.

Support learned/user-defined concept mapping.

Acceptance:
- `skincare → Health/Medical` can override generic model prior.

## PEI-064 Personalization context integration

Status: done — backend-only bounded ledger memory, opaque prompt labels and
shared deterministic mapping/preference policy implemented; independent FULL review
approved. [Design](docs/specs/2026-11-01-pei-064-personalization-context-design.md)
and [validation](docs/validation/pei-064.md): 34 new cases, 158 focused checks pass;
Ruff/format/mypy pass. Full suite: 3544 passed, 9 sandbox failures, 276
extra-database skips, 24 Redis-fixture setup errors. Assigned-Redis rerun: 24 passed,
1 unchanged-HEAD rate-limit integration failure (category-preference writes).
No migration/API/UI changes; supervisor owns live evaluation and git writes.

Feed relevant memory to semantic provider.

Acceptance:
- no other ledger's history appears in context.

## PEI-065 Learned rules UI

Status: done — ledger-scoped merchant/mapping APIs and `/learned` management UI;
independent review passed. Final backend focused 131 and frontend full 1397 passed.
Scoped backend full: 3653 passed, 276 scope skips, 9 sandbox harness failures.
Supervisor browser/build checks remain; no migration or financial write-path change.
See [design](docs/specs/2026-11-01-pei-065-learned-rules-ui-design.md) and
[validation](docs/validation/pei-065.md), including the initial validation scope error.

View/remove explicit learned rules and merchant summaries.

Acceptance:
- deleting a rule does not delete historical transactions.

---

# Milestone 7 — Refunds & Reimbursements

## PEI-070 Transaction relations

Status: done — backend-only relations, partial refunds and independent FULL review
complete. [Design](docs/specs/2026-11-01-pei-070-transaction-relations-design.md)
and [validation](docs/validation/pei-070.md): 102 final focused checks pass;
full suite completed, with 32 residual sandbox process-inspection failures recorded
separately. Transaction response shapes unchanged; linking UI remains PEI-076.

Implement refund/reversal/duplicate relation model.

Acceptance:
- partial relation amount supported.

## PEI-071 Reimbursement group schema/API

Status: done — backend groups, lifecycle, scoped CRUD and cursor pagination.
Independent FULL review approved; 127 new cases pass. Full-suite environment limits
are recorded in [validation](docs/validation/pei-071-073.md);
[design](docs/specs/2026-11-01-pei-071-073-reimbursements-design.md).

Implement groups/status.

Acceptance:
- open/submitted/partial/reimbursed lifecycle.

## PEI-072 Reimbursement expenses

Status: done — backend partial expense membership, exact cross-group limits and tenant isolation.
Independent FULL review approved; 127 new cases pass. Full-suite environment limits
are recorded in [validation](docs/validation/pei-071-073.md);
[design](docs/specs/2026-11-01-pei-071-073-reimbursements-design.md).

Attach multiple expenses, with partial reimbursable amount.

Acceptance:
- foreign-ledger transaction rejected.

## PEI-073 Reimbursement payments

Status: done — backend inflow membership, derived totals, void handling and kind warnings.
Independent FULL review approved; 127 new cases pass. Full-suite environment limits
are recorded in [validation](docs/validation/pei-071-073.md);
[design](docs/specs/2026-11-01-pei-071-073-reimbursements-design.md).

Attach one/multiple inflow payments.

Acceptance:
- backend recomputes reimbursed total.

## PEI-074 Reimbursement group UI

Status: done — independently reviewed Claims routes, optional transaction
entry and approved server-computed list `difference`; frontend gates and 134 focused
backend tests pass. Desktop/mobile browser execution remains with the supervisor.
See [design](docs/specs/2026-11-01-pei-074-reimbursement-ui-design.md) and
[validation](docs/validation/pei-074.md) for full-suite environment limits.

Create/view/edit claim.

Acceptance:
- displays submitted/reimbursed/difference.

## PEI-075 Optional reimbursement suggestion

Status: done — deterministic claim/forgotten-expense suggestions, optional detail UI
and transaction-preserving audited dismissal. Independent FULL review approved;
56 final focused backend tests and 1,381 frontend tests pass. Full-suite sandbox
failures/restricted skips and supervisor desktop/mobile browser checks are recorded in
[validation](docs/validation/pei-075-076.md);
[design](docs/specs/2026-11-01-pei-075-076-suggestions-design.md).

Semantic system may surface candidates.

Acceptance:
- dismiss leaves transaction untouched;
- suggestion never mandatory.

## PEI-076 Refund matching suggestion

Status: done — bounded Decimal refund ranking requires merchant/payment evidence;
explicit editable linking uses existing relation APIs. Independent FULL review approved;
56 final focused backend tests and 1,381 frontend tests pass. Full-suite sandbox
failures/restricted skips and supervisor desktop/mobile browser checks are recorded in
[validation](docs/validation/pei-075-076.md);
[design](docs/specs/2026-11-01-pei-075-076-suggestions-design.md).

Provide optional candidate match.

Acceptance:
- no auto-link solely on amount.

---

# Milestone 8 — Reporting & Search

## PEI-080 Cash-flow report

Status: implemented — backend cash-flow API with ledger-local dates, per-currency
monthly series and separate transfer totals. Independent FULL review approved;
314 focused tests and Ruff/format/mypy passed. Full suite: 3,587 passed,
276 policy skips; four initial failures cleared on retest. Nine sandbox failures
and one pre-existing write-rate-limit integration failure remain.
See [validation](docs/validation/pei-080-081.md).

Acceptance:
- timing reflects actual inflow/outflow dates;
- transfers excluded from spending/income totals.

## PEI-081 Adjusted personal-spending report

Status: implemented — original-period category attribution for refunds and
reimbursements, exact largest-remainder splits, explicit overpayments and capped
adjustment details. Independent FULL review approved; 314 focused tests and
Ruff/format/mypy passed. Full suite: 3,587 passed, 276 policy skips; four initial
failures cleared on retest. Nine sandbox failures and one pre-existing
write-rate-limit integration failure remain.
See [design](docs/specs/2026-11-01-pei-080-081-reports-design.md) and
[validation](docs/validation/pei-080-081.md).

Acceptance:
- later linked reimbursement/refund adjusts original economic period;
- original transaction remains visible.

## PEI-082 Desktop reports

Status: implemented — `/reports` distinguishes cash flow and personal spending,
with URL month/range selection, category tables/bars, dated adjustment links and
merchant ranking. Independent review passed; frontend typecheck/lint/format and
1,396 unit tests passed; backend focused suite 201 passed plus Ruff/format/mypy.
Full backend run: 3,642 passed, 276 policy skips; three route-inventory failures
fixed and passed on recheck. Nine sandbox failures remain. Supervisor-only browser/
build checks found disclosure-role and phone readout-position regressions;
follow-up fixes await supervisor browser rerun; see [validation](docs/validation/pei-082.md).
No existing browser assertions changed.
See [design](docs/specs/2026-11-01-pei-082-desktop-reports-design.md).

Category/month/merchant views.

Acceptance:
- clear distinction cash flow vs adjusted spending.

## PEI-083 Structured search

**Status:** Done — backend + frontend implemented and independently reviewed.
Existing transaction listing now supports combinable structured filters and stable
scoped cursors; History adds expanded filters, active chips, URL restoration and
bounded merchant lookup. No migration needed after synthetic EXPLAIN.
Validation: backend focused 141 passed / 3 policy skips plus final 43 new-search
tests passed; full backend 3,710 passed / 280 policy skips / 6 known sandbox `ps`
failures. Frontend typecheck/lint/format and 1,435 unit tests passed. Browser/build
execution is assigned to the supervisor; human functional acceptance NOT RUN.
See [design](docs/specs/2026-11-01-pei-083-structured-search-design.md) and
[validation / browser commands](docs/validation/pei-083.md).

Search/filter by:
- merchant;
- category;
- date;
- amount;
- payment;
- evidence;
- reimbursement.

## PEI-084 Evidence inbox

Status: Implemented — filtered inbox, aggregate counts and sequential failed retries; focused/backend and frontend checks passed. Supervisor browser validation pending. See [validation](docs/validation/pei-084-085.md).

List processed bundles/proposals.

Acceptance:
- ready/review/failed states;
- bulk actions optional.

## PEI-085 Export

Status: Implemented — bounded authenticated CSV/JSON export with reconciliation proof and independent full review. Supervisor browser validation and six existing sandbox process checks pending. See [design](docs/specs/2026-11-01-pei-084-085-inbox-export-design.md) and [validation](docs/validation/pei-084-085.md).

CSV + JSON.

Acceptance:
- exported totals reconcile with database.

---

# Milestone 9 — XPS Production

## PEI-090 Production Compose

Status: Implemented — supervisor runtime/full-suite validation pending. See [design](docs/specs/2026-11-01-pei-090-production-compose-design.md), [operations](docs/operations/xps-deploy.md), and [validation](docs/validation/pei-090.md).

Add:
- frontend;
- backend;
- worker;
- postgres;
- redis;
- minio;
- proxy.

Acceptance:
- persistent volumes;
- health checks;
- restart policies.

## PEI-091 Tailscale private access

Status: implemented; local validation recorded in [PEI-091/092/095 validation](docs/validation/pei-091-092-095.md). Private XPS/Supabase configuration and live acceptance **pending operator**.

Document/configure private-only access.

Acceptance:
- phone can use app off home Wi-Fi through tailnet;
- DB/Redis/MinIO admin not publicly exposed.

## PEI-092 Production auth redirect configuration

Status: implemented; local validation recorded in [PEI-091/092/095 validation](docs/validation/pei-091-092-095.md). Private XPS/Supabase configuration and live acceptance **pending operator**.

Acceptance:
- login works on private hostname;
- no auth bypass.

## PEI-093 Backup automation

Status: implemented; offline tests/static checks passed; supervisor Docker/offsite acceptance pending. See `docs/validation/pei-093-094.md`.

Postgres + object storage encrypted offsite backup.

Acceptance:
- scheduled job;
- backup failure visible.

## PEI-094 Restore drill

Status: implemented; offline verification/cleanup tests passed; supervisor end-to-end restore proof pending. See `docs/validation/pei-093-094.md`.

Acceptance:
- restore into clean test environment;
- transactions + evidence verified.

## PEI-095 Production smoke tests

Status: implemented; local validation recorded in [PEI-091/092/095 validation](docs/validation/pei-091-092-095.md). Private XPS/Supabase configuration and live acceptance **pending operator**.

Playwright or scripted checks:
- login;
- manual transaction;
- upload;
- proposal;
- evidence view;
- reimbursement;
- report.

---

# Milestone 10 — Hardening Before Sharing

## PEI-100 Rate limiting

Protect auth-adjacent and upload/processing endpoints.

Status: implemented — explicit Redis-backed route budgets, verified-user/IP keying,
trusted Caddy ingress, safe 429/503 handling and frontend recovery messages.
Independent FULL security review approved. Focused backend 96 passed; frontend
1,293 passed; lint/format/types passed. Full backend: 3,338 passed, 276 single-DB
policy skips, 9 sandbox process/browser failures, plus one cache-related packaging
failure that passed on rerun. No unrestricted full-suite or human acceptance claim.
See [design](docs/specs/2026-11-01-pei-100-rate-limiting-design.md) and
[validation/handoff](docs/validation/pei-100.md) for limits, proof and exclusions.

## PEI-101 MFA settings/documentation

Status: implemented — native Supabase TOTP Security sheet, enrollment/cancellation,
challenge before ledger bootstrap, fresh AAL2 factor removal, persisted local MFA
policy and audited AAL2-only policy endpoint. Password-only AAL1 tokens cannot
access data after the flag is set, including after refresh. Recovery documents
verified operator SQL. Independent FULL review approved; 191 focused backend tests
and 1,449 frontend tests pass. Full backend has 3,765 passes, 280 policy skips and
six sandbox process failures; validation/review is recorded in
[ADR-0030](docs/adr/0030-account-deletion-semantics.md),
[operations](docs/operations/mfa.md) and [validation](docs/validation/pei-101-102.md).
Supervisor desktop/mobile Playwright and live-provider acceptance remain unrun.

## PEI-102 Account export/deletion plan

Status: implemented — recent-auth, typed-confirmation ledger/account deletion and
access-only membership removal; shared history survives with erased authors.
Post-commit private evidence cleanup has durable retries and a counts-only orphan
purge command. Counts-only hashed tombstones survive deletion and prevent automatic
local-account recreation. Supabase account deletion remains an operator action.
Migration 0026 is additive with guarded rollback. Independent FULL review approved;
see [design](docs/specs/2026-11-01-pei-101-102-mfa-account-design.md),
[operations](docs/operations/account-data.md) and [validation](docs/validation/pei-101-102.md)
for full-suite results/exclusions and deferred browser commands. Export opens the
existing Account action; supervisor must wire the `account-export` entry ID at
integration because PEI-085's component is absent from this worktree.

## PEI-103 Signup/invite policy

Status: default chosen by supervisor; user confirmation pending. Implemented
invite-only via an operator-managed allowlist, with explicit public mode.
Every authenticated request checks admission; removal blocks access without
deleting data. Stable frontend denial includes sign-out and no retry loop.
See [design](docs/specs/2026-10-31-pei-103-signup-policy.md),
[ADR 0031](docs/adr/0031-invite-only-signup.md),
[operations](docs/operations/auth.md), and [validation](docs/validation/pei-103.md).

## PEI-104 Production monitoring

Alerts for:
- backup failure;
- disk/object capacity;
- worker failures;
- server errors.

Status: implemented — private five-minute monitor, bounded service/capacity checks,
fixed-text webhook alerts with persistent deduplication/recovery, and internal 5xx
counter blocked by Caddy. Independent review passed; supervisor local-stack alert
and proxy/volume runtime acceptance pending. Validation results and exact commands:
[PEI-104 validation](docs/validation/pei-104.md);
[operations](docs/operations/monitoring.md). No migration or new dependency.

## PEI-105 Security review

Status: automated review done (2026-11-01): tenant isolation, upload abuse, signed URL, rate-limit and auth suites green; gitleaks 0 findings; pip-audit and pnpm audit findings triaged and fixed (pypdf, pyasn1, Next.js, zod), both audits clean. Live penetration test of the deployed XPS stack pending the operator deployment. See [validation](docs/validation/pei-105.md).

Run:
- tenant isolation suite;
- dependency scan;
- upload abuse tests;
- signed URL tests;
- secret scan.

Only after PEI-100..105 should the app be treated as ready for broader sharing.

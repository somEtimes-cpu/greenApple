# PEI-025 Manual Entry UI Implementation Plan

**Current disposition — 2026-10-16:** current assignments come from the sole lead
named in [development coordination](../../../CODEX_START_HERE.md#development-coordination).
[ADR-0010](../../adr/0010-pei-025-coordination-and-review-policy.md) supersedes
CONTROL authorization/handoffs and the mandatory human keyboard-only/VoiceOver
sign-off conditions in Tasks 14/18 and the coverage table. Keep actual labels,
keyboard operation, focus, announcements and automated accessibility regressions.
**Human functional acceptance: NOT RUN**; retiring manual sign-offs does not
complete a task, certify accessibility or accept PEI-025. Mac R2.1 remains
**CLOSED BLOCKED**. The [October 16 visual direction](../../design/2026-10-16-approved-visual-direction.md)
governs appearance where it differs from earlier design language.

The original plan status, preflight hashes, checkout observations and commands
below are historical reference, not a fresh execution assignment. Existing
financial, authorization, privacy and automated-validation contracts remain.

**Status: plan for review; implementation is not authorized by this document.**
PEI CONTROL approved all sixteen decisions in the
[design](../specs/2026-10-08-pei-025-manual-entry-ui-design.md). That approval
supersedes the design's historical review-status wording; the design remains
unchanged. This assignment creates only this plan. No code, tests, configuration,
dependencies, authority documents or ADRs are changed, and no runtime validation,
commit, merge, push or PEI-026 work is performed.

**Goal:** replace basic spreadsheet manual entry with exact-money create,
readable basic history, detail, deliberate edit and void, on desktop and mobile.
PEI-026 will extend this history/client/pagination; all filter controls and richer
history behavior remain deferred.

**Architecture:** client-only financial rendering beneath the existing root
AuthProvider; one tab-memory TransactionWorkspace owns the selected membership,
references, displayed page/cursor stack, one draft and request ownership. Typed
helpers use only the existing authenticated request facade. PostgreSQL and the
accepted PEI-024 API remain financial and authorization authorities. No production
backend change, migration, infrastructure, new dependency or auth redesign.

**Planning convention:** one document under `docs/superpowers/plans/`, containing
the task checklist and checkpoints. No duplicate `tasks/plan.md` or `tasks/todo.md`.
There are **18 implementation tasks**, preceded by an execution preflight. Commands
and commits below are instructions for a later authorized executor, not evidence
of execution. Proceed sequentially; this plan does not authorize delegation.

## Baseline and execution preflight

| Evidence inspected for this plan | Value |
|---|---|
| Accepted PEI-024 / current HEAD | `8f82c055b30037d48bb9d4dcf3290dbf7cf61d9f` |
| Current branch | `pei-024-transaction-api` |
| Divergence from accepted predecessor | `0 / 0` |
| Tracked/staged source changes | None |
| Initial status | Only `?? docs/specs/2026-10-08-pei-025-manual-entry-ui-design.md` |
| Approved design SHA-256 | `309fc2dbeed44d491c9f01728d98151cf295d42cf1c70f6ea552270bc0ac97c9` |
| Expected plan-delivery status | The same untracked design plus this untracked plan |

- [ ] Obtain explicit implementation authorization after plan review. Re-read
  repository and nested AGENTS, CODEX_START_HERE, relevant DESIGN,
  V1_ENGINEERING_SPEC, SECURITY, PEI-025 in IMPLEMENTATION_PLAN, approved design,
  ADR-0004 and predecessor testing/validation guides. Deployment is unchanged;
  a newly required deployment change needs DEPLOYMENT review and scope resolution.
- [ ] Verify HEAD, ancestry, status, design hash and `git diff --check`. Stop on
  unexpected source changes or design drift. Preserve existing branches, user
  work and both approved documents. Do not reset, rebase, cherry-pick, clean or
  import an unaccepted predecessor correction.
- [ ] In the existing checkout, create `codex/pei-025-manual-entry-ui` from the
  exact accepted HEAD if that name is available. A collision requires inspection,
  not replacement. Do not create another worktree merely for this ticket.
- [ ] Verify installed locked tools and available browser/PostgreSQL prerequisites.
  Do not install, upgrade, loosen tests or claim acceptance from skipped checks.
  Fresh test databases must pass the existing local `pei_*_test` guard and empty
  schema check. Never point tests at personal financial data or print a DSN.
- [ ] If commits are authorized, preserve design/plan in a document-only commit
  using exactly their two paths. Subsequent suggested commits below are local,
  explicit-path commits after targeted green validation. Never `git add .`.

```sh
git rev-parse HEAD
git branch --show-current
git rev-list --left-right --count 8f82c055b30037d48bb9d4dcf3290dbf7cf61d9f...HEAD
git status --short --untracked-files=all
git diff --check
shasum -a 256 docs/superpowers/specs/2026-10-08-pei-025-manual-entry-ui-design.md
```

## Binding implementation boundaries

1. Money remains a nonnegative magnitude plus direction. Browser draft strings
   become integer ten-thousandths using `BigInt`, never Number/parseFloat/toFixed
   or numeric JSON. ES2017 stays unchanged: use `BigInt("10000")`, not bigint
   literals. Backend Decimal/NUMERIC remains authoritative; no FX/minor-unit rounding.
2. Positive creates and edits require a successfully loaded current-scope Category
   list and valid exact classifications, **including metadata-only edits**. A failed
   Category initial load or refresh preserves the entire draft and blocks positive
   Save until recovery. Zero with `[]`, reads and void remain independent. Never
   silently fill Unclassified, remove incompatible rows or rebalance money.
3. Read schemas preserve representable legacy values; write validation applies
   only to supplied new/changed values. A full Detail is never spread into PATCH.
   Allocation equality is an order-independent Category/exact-amount comparison.
4. One root coordinator remains the only credential/refresh authority. A narrow
   synchronous lifecycle observer invalidates private memory **before** a new-account
   render, result publication or navigation. Effects that clear after render are
   insufficient. No token props, feature SDK client, domain storage or auth event bus.
5. Once create invokes the request facade, cancellation, unavailable/contract
   failure, 500 and every 503 are uncertain. Expected validated current-owner 4xx
   can be definite rejection. No automatic mutation replay, inferred receipt,
   deduplication, matching-row adoption or duplicate cleanup.
6. Uncertain create draft/flag survives same-scope history, paging, refresh,
   candidate detail and return. Only deliberate discard, exact-attempt validated
   success or private-state invalidation clears it. Confirm “Save as another
   transaction” before a new attempt; a matching record proves nothing.
7. Exact PEI-024 query keys are approved on authenticated API requests only.
   This UI uses `status=all`, `limit=50`, optional opaque cursor; lookups use
   `status=all`. Cursors/filter values never enter navigation URLs, history state,
   persistence, analytics or diagnostics. Do not build unused advanced-filter machinery.
8. No ETag/version guarantee: minimal PATCH reduces accidental overwrite, but the
   last valid serialized mutation wins. No status PATCH, delete or restore UI.
   Void uses a bodyless POST and preserves history.
9. Every financial request explicitly uses no-store, the accepted same-origin
   rewrite, cookie omission and redirect rejection. Generic 401 locks private UI;
   it does not invoke a new refresh/rebootstrap loop. Recovery uses existing auth actions.
10. Keep production nonce CSP and Zod jitless. All new server shells are generic
    and dynamic, with no financial HTML/RSC props/metadata. No screenshots, traces,
    videos, HAR, storageState, HTML reports or raw private diagnostics, even for
    synthetic financial fixtures. Safe reporter output is not the artifact boundary.

## Source and reuse map

All paths below are repository-relative. “New” means absent at the inspected
baseline; “modify” names existing files. No wildcard staging is implied.

| Existing source | Required reuse / limitation |
|---|---|
| `frontend/lib/api.ts`, `frontend/lib/auth/session.ts`, `frontend/lib/auth/provider.ts` | Existing request cancellation, safe failures, bearer closure, SDK and session lifetime. Extend only the API error allowlist and AuthProvider bridge; no coordinator/provider rewrite. |
| `frontend/app/auth-provider.tsx`, `auth-view.tsx`, `layout.tsx`, `page.tsx` | One root, existing login/recovery/sign-out shell and ledger list. Preserve predecessor behavior while adding protected children and ledger actions. |
| `frontend/lib/me.ts` | Required timezone/base currency/current memberships; existing Zod jitless setup. Missing timezone is contract failure. |
| `backend/app/provisioning/service.py`, `settings.py` | `MeLedger.timezone` is required; `_ledger_response` calls `validate_timezone`, backed by ZoneInfo/available_timezones. Do not add a timezone API or silently use device/UTC. |
| `backend/app/transactions/contracts.py`, `transactions/http.py`; `docs/testing/transaction-api.md` | Exact five operations, DTOs, errors, body limits, PATCH omission and cursor semantics. No frontend invented response fields or backend changes. |
| Category/PaymentMethod contracts/HTTP; `docs/testing/categories.md`, `payment-methods.md` | Lists only, inactive history, actual protected fallback identity, optional Cash, safe card descriptors. No new management UI or nonexistent detail/management links. |
| `frontend/tests/e2e/auth-support.ts`, `tests/safe-reporter.ts`, `playwright.config.ts` | Installed SDK through mocked provider HTTP, deterministic gates, safe counts, production build, Chromium desktop/Pixel 7 projects, no retained artifacts. |
| `backend/tests/frontend_session_e2e.py`, `acceptance_process.py` | Separate real auth runner; test-owned processes, private fixtures, bounded shutdown, artifact scanner. Preserve its independent invocation. |
| `backend/tests/transaction_api_support.py`, `transaction_support.py`, `tenant_support.py`, `conftest.py` | Full eight-table snapshots, exact mutation witnesses, private test/fixture boundaries, actual JWT/JWKS and guarded PostgreSQL ownership. Reuse without weakening them. |

## Task order and coverage

| Task | Slice | Depends on |
|---|---|---|
| 1 | Exact money primitives | Preflight |
| 2 | Strict read DTOs | 1 |
| 3 | Scoped resource client and fixed errors | 2 |
| 4 | Draft, reference eligibility and minimal serialization | 1–3 |
| 5 | Synchronous root auth lifecycle bridge | Preflight |
| 6 | Private workspace and attempt ownership | 3–5 |
| 7 | Accessible confirmations | Preflight |
| 8 | Reference selectors and exact allocation editor | 4, 7 |
| 9 | Shared create/edit form | 6–8 |
| 10 | Basic responsive history and cursor controls | 3, 6 |
| 11 | Detail and deliberate void | 6, 7, 10 |
| 12 | Route/shell integration and CSP | 9–11 |
| 13 | Recovery, uncertainty and navigation integration | 12 |
| 14 | Mocked production-browser journeys | 13 |
| 15 | Private real-backend browser harness | 3; start before 16 |
| 16 | Real PostgreSQL/JWT/proxy financial acceptance | 14, 15 |
| 17 | Native failure/privacy and cleanup controls | 14–16 |
| 18 | Full gates, manual accessibility and evidence | 1–17 |

Each task starts with the specified failing behavioral tests, then the smallest
implementation, then the same tests green. A missing dependency, unavailable DB,
syntax/import mistake or configuration failure is not the intended red evidence.
Use safe test names and boolean comparisons for private values; never print
payloads/DOM to debug red tests. Task 17 verifies the native failure boundary.
Tasks 1–11 establish directly testable pieces; Task 12 joins them into navigable
routes. Do not release the partially assembled feature or claim acceptance early.

## Task 1 — Exact money without a dependency

**Files:** new `frontend/features/transactions/money.ts` and
`frontend/tests/unit/transaction-money.test.ts`. **Scope:** small. **Depends:** preflight.

**Interface:** `parseDraftMoney(raw)` returns incomplete/invalid/valid with fixed
reason codes; valid carries `units: bigint` and canonical four-place string.
`parseWireMoney`, `formatMoneyUnits` and `allocationBalance` share the same bounded
integer representation. BigInt never leaves internal calculation/validation.

- [ ] Red: test empty/`.` incomplete, `.5`, leading zeros and trailing dot;
  fourth decimal and one-unit remainder; exact maximum and overflow; zero;
  32-character bound before expansion; >4 fractional digits including trailing
  zero; whitespace, signs, grouping, exponent, non-ASCII digits and excessive
  integer digits. Assert `0.1000 + 0.2000 = 0.3000` exactly, not through Number.
- [ ] Implement full-match strict wire grammar from design §3, draft conveniences
  only as §6 permits, and visible canonical formatting for blur/submit. Reject
  negative amounts. Keep arithmetic/currency-code display separate; no rounded
  currency formatter. Balance identifies exact remaining versus over-allocation.
- [ ] Green and inspect exports: no float conversion, decimal package, tsconfig
  change, bigint literal or speculative financial helper.

```sh
pnpm --filter frontend test -- tests/unit/transaction-money.test.ts
pnpm --filter frontend typecheck
git add -- frontend/features/transactions/money.ts frontend/tests/unit/transaction-money.test.ts
git commit -m "feat: add exact manual-entry money primitives"
```

## Task 2 — Validate accepted read contracts without rejecting legacy history

**Files:** new `frontend/features/transactions/contracts.ts`,
`frontend/tests/unit/transaction-contracts.test.ts`. **Scope:** small. **Depends:** 1.

**Interface:** export inferred `TransactionSummary`, `TransactionDetail`,
`TransactionList`, `CategoryList`, `PaymentMethodList` and their strict Zod schemas.
Use exact PEI-024 names/nullability, UUIDs, four-place money, real dates and aware
UTC response timestamps; no arbitrary response-to-form casts. Establish jitless
configuration in this module before any schema compilation, including direct imports.

- [ ] Red: reject unknown/missing fields, numeric money, malformed UUID/date/
  timestamp/cursor and malicious success objects. Pin real JSON shapes for all
  seven resource operations from accepted source. Check lookup booleans, enums,
  safe descriptor fields, server order and distinguish list wrappers.
- [ ] Implement read-only schemas without the new-write currency catalog, text
  length, positive-row/100-row/allocation-balance or direction-kind repair rules.
  Readable legacy >100-row/unbalanced aggregates remain readable. No invented
  category name, allocation identity/provenance, ledger ID, total or receipt field.
- [ ] Green: timestamps preserve microsecond strings; rendering/parse never
  rewrites historical values. Body values/Zod issue data cannot reach diagnostic copy.

```sh
pnpm --filter frontend test -- tests/unit/transaction-contracts.test.ts tests/unit/me.test.ts
git add -- frontend/features/transactions/contracts.ts frontend/tests/unit/transaction-contracts.test.ts
git commit -m "feat: validate transaction and reference read contracts"
```

## Task 3 — Small scoped API helpers and safe error classifications

**Files:** new `frontend/features/transactions/api.ts`,
`frontend/tests/unit/transaction-api.test.ts`; modify `frontend/lib/api.ts`,
`frontend/tests/unit/api.test.ts`. **Scope:** medium. **Depends:** 2.

**Interface:** helpers take the root `request` function plus validated ledger UUID,
operation fields and AbortSignal. Expose list/detail/create/patch/void and the two
reference lists. List accepts only an optional cursor; all other basic parameters
are fixed. No feature headers, credentials, raw fetch, generic query builder or retry.

- [ ] Red: assert exact method/path/query/body/schema/no-store for seven operations;
  bodyless void (no `{}`), full Detail validation on mutation, bounded opaque cursor
  encoded once, UUID path rejection, no extra/duplicate keys and no payload logging.
  Existing credential rotation, cancellation and malicious error tests must stay green.
- [ ] Add only exact safe status/code pairs in design §11: 403 role denial; 409
  voided/transaction state/allocation state; 413/415; 422 validation/balance/category/
  payment eligibility; 503 category/payment/authorization/transaction unavailable.
  Retain existing codes and generic unknown handling. Add fixed local error mapping
  in the feature client; never use backend message/details as UI copy.
- [ ] Pin create classification: after request invocation unavailable/cancelled/
  contract/500/all503 are uncertain, even when dispatch cannot be proven. Only a
  validated known expected 4xx with current ownership is definite rejection;
  unknown/malformed intermediary errors remain conservative. This must not add
  dispatch evidence, generic refresh or POST replay to the shared transport.

```sh
pnpm --filter frontend test -- tests/unit/transaction-api.test.ts tests/unit/api.test.ts tests/unit/transport.test.ts tests/unit/auth-session.test.ts
git add -- frontend/features/transactions/api.ts frontend/tests/unit/transaction-api.test.ts frontend/lib/api.ts frontend/tests/unit/api.test.ts
git commit -m "feat: add scoped transaction API helpers"
```

**Checkpoint A:** run the targeted suites above and frontend lint/typecheck.
Compare client DTOs/paths/errors to accepted backend source. Stop if correctness
requires changing PEI-024 or introducing an unapproved dependency.

## Task 4 — Draft values, eligibility and precise create/PATCH serialization

**Files:** new `frontend/features/transactions/draft.ts`,
`frontend/features/transactions/references.ts`,
`frontend/tests/unit/transaction-draft.test.ts`,
`frontend/tests/unit/transaction-references.test.ts`.
**Scope:** medium. **Depends:** 1–3. `references.ts` contains only the shared pure
eligibility/fallback rules needed by draft validation and selectors, not a repository layer.

**Interfaces:** immutable read baseline separate from editable string fields and
stable local row keys; `newDraft(ledger, now)`, `editDraft(detail)`,
`validateDraft(draft, referenceState)`, `serializeCreate`, `serializePatch`,
`isDirty`. Return fixed field/section error codes, and `unchanged` instead of an
empty PATCH. JSON fields use canonical strings and only the public write DTO.

- [ ] Red money/classification cases: complete positive sum, zero/`[]`, explicit
  zero clear, duplicate/101 rows, one-unit under/over, retained incompatible rows,
  missing fallback, ordinary valid set without fallback, Category load/refresh
  failure blocking every positive edit including metadata-only, recovery validating
  the unchanged draft, inactive equal-pair retention versus changed amount, restore
  an original pair before save, >100-row legacy omission versus explicit replacement.
- [ ] Red scalar/diff cases: exact direction-kind matrix; both merchant/source;
  four-place equality; reorder-only and edit/revert no-op; metadata/kind-only
  omission; amount/direction/currency requiring full set; five nullable clears
  (`occurred_at`, merchant, source, method, notes); untouched invalid legacy text/
  currency omitted; changed values meet code-point/control/UTF-8/normalization
  rules. Currency uses uppercase shape locally, backend pinned catalog authoritative.
  Bound serialized UTF-8 body at 65,536 bytes; no UI numeric JSON or BigInt serialization.
- [ ] Red dates/references: ledger-zone day differs from device day near midnight,
  DST and leap/year boundaries; browser cannot apply required zone => blank new
  date with explicit help, never fallback or clear an entered date. Optional aware
  timestamp uses exact text, ≤6 fractional digits, rejects unknown offset `-00:00`,
  invalid dates/time/UTC overflow; untouched timestamp preserves microseconds.
  Active cash/card/null, unchanged inactive method omission, changed inactive
  rejection, lookup failure allowing null create/unchanged method edit. Missing
  required timezone remains `/me` failure rather than form fallback.
- [ ] Implement and green: identify fallback by current-ledger `is_system`, active,
  both scope and reserved case-insensitive name together, never name alone. Preserve
  list order and distinct IDs with identical labels. Do not infer facts from failed
  lookup. No silent field deletion, category substitution, timestamp fabrication or
  provenance fields. Validate classifications independently from deciding to omit them.

```sh
pnpm --filter frontend test -- tests/unit/transaction-draft.test.ts tests/unit/transaction-references.test.ts tests/unit/transaction-money.test.ts
git add -- frontend/features/transactions/draft.ts frontend/features/transactions/references.ts frontend/tests/unit/transaction-draft.test.ts frontend/tests/unit/transaction-references.test.ts
git commit -m "feat: model manual drafts and minimal transaction patches"
```

## Task 5 — Synchronous lifecycle observation on the existing AuthProvider

**Files:** modify `frontend/app/auth-provider.tsx`; new
`frontend/tests/unit/auth-lifecycle.test.tsx`. **Scope:** small. **Depends:** preflight.

**Interface:** add `observeState(listener: (state: AuthState) => void): () => void`
to the existing context. It immediately supplies the current snapshot and observes
every coordinator transition with the same root lifetime. It exposes no credential,
token revision, principal or SDK storage. This is a private-state invalidation
bridge, not a second coordinator or general event service.

- [ ] Red: instrument synchronous event ordering with React batched transitions
  authenticated A → unauthenticated/authenticating → authenticated B; observer
  clears A before React subscription notification and before any B render. Cover
  immediate registration, temporary state, root disposal, Strict Mode setup/cleanup,
  unregister and events between registration and rendering. Assert one coordinator.
- [ ] Wrap the existing coordinator subscription so workspace observers finish
  before the React listener is notified; bind/unbind them across the same root
  lifetime and invalidate on disposal. Do not replace subscription with a passive
  effect on `state`, or let an observer failure continue publishing private content.
- [ ] Green all predecessor provider/session/view tests. Keep start/dispose,
  bootstrap-only retry, SDK refresh and existing sign-in/out semantics intact.

```sh
pnpm --filter frontend test -- tests/unit/auth-lifecycle.test.tsx tests/unit/auth-provider.test.ts tests/unit/auth-session.test.ts tests/unit/auth-view.test.tsx
git add -- frontend/app/auth-provider.tsx frontend/tests/unit/auth-lifecycle.test.tsx
git commit -m "feat: expose synchronous auth lifecycle cleanup"
```

## Task 6 — One private workspace, with owned requests and save attempts

**Files:** new `frontend/features/transactions/workspace.tsx`,
`frontend/tests/unit/transaction-workspace.test.tsx`.
**Scope:** medium behavior, two files. **Depends:** 3–5.

**Interface:** `TransactionWorkspaceProvider` / `useTransactionWorkspace` expose
selected current `/me` membership, references, one displayed history page/cursor
stack, current detail and one create-or-edit draft. A small internal synchronous
store/ref snapshot owns lifecycle transitions; React subscribes to published safe
snapshots. Do not add a store package or cache framework. Attempt tokens capture
user/ledger/workspace revision, request sequence, draft revision and navigation intent.

- [ ] Red lifecycle table from design §12: usable token rotation keeps form;
  initializing/bootstrap/temporary restoration hides all private content and locks
  one draft; same verified user/member unlocks after fresh lookups; terminal states,
  explicit sign-in, logout, other user or missing membership purge synchronously.
  Compare auth snapshot at every async publication boundary. Lost role makes
  read-only; selected ledger switch clears all scoped state after deliberate confirmation.
- [ ] Red request/attempt tests use deterministic deferred promises: out-of-order
  pages/details/lookups, old success and old error after abort/account switch,
  mutation cancellation during rotation, double-submit/Enter/Strict Mode, leave
  pending form then receive success, discard pending draft, and root disposal.
  Stale work cannot alter data/error/spinner, toast, draft or route; response UUID
  is usable only by its current exact attempt. Abort alone is not the assertion.
- [ ] Implement one synchronous owner for the draft/attempt outside route components.
  Lock retains no displayable snapshot; purge clears baseline, rows, lookups,
  selection, pages/cursors and operations before publishing new scope. Register
  auth observation before any private display is possible, with initial neutral
  gating. No side effects in render, persistent domain data or credentials in state.
  Pending save survives form unmount; matching history results do not affect it.
  Resource 401 locks the workspace without mutating coordinator authority.

```sh
pnpm --filter frontend test -- tests/unit/transaction-workspace.test.tsx tests/unit/auth-lifecycle.test.tsx tests/unit/auth-session.test.ts
git add -- frontend/features/transactions/workspace.tsx frontend/tests/unit/transaction-workspace.test.tsx
git commit -m "feat: own transaction drafts within authenticated workspace"
```

**Checkpoint B:** exact serializers and lifecycle ordering must be green before
forms mount. Review the Category-failure predicate, no-op PATCH, same-account
locked retention and cross-account purge together. Run frontend lint/typecheck;
stop rather than weaken these invariants to simplify React wiring.

## Task 7 — Small accessible confirmation dialog

**Files:** new `frontend/features/transactions/confirm-dialog.tsx`,
`frontend/tests/unit/transaction-dialog.test.tsx`.
**Scope:** small. **Depends:** preflight.

**Interface:** native `<dialog>` with named heading/body/actions, controlled open,
explicit confirm callback, pending latch and originating focus target. Use only for
discard, void and uncertain resend; no generic modal framework or dialog form.

- [ ] Red: Cancel receives initial focus; Escape/backdrop policy does not confirm;
  keyboard Tab stays in native modal; close returns focus to surviving trigger;
  missing/unmounted trigger gets a safe destination; repeated confirm cannot
  repeat pending work; unmount closes and removes listeners.
- [ ] Implement the browser-native dialog and minimal jsdom method stubs for unit
  tests. Actual focus trapping/Escape requires Task 14 browser proof. Use the
  design's void/discard/possible-duplicate copy; no Delete/Undo promise.

```sh
pnpm --filter frontend test -- tests/unit/transaction-dialog.test.tsx
git add -- frontend/features/transactions/confirm-dialog.tsx frontend/tests/unit/transaction-dialog.test.tsx
git commit -m "feat: add deliberate transaction confirmations"
```

## Task 8 — Existing references and an exact allocation editor

**Files:** new `frontend/features/transactions/reference-selectors.tsx`,
`frontend/features/transactions/allocation-editor.tsx`,
`frontend/tests/unit/transaction-selectors.test.tsx`,
`frontend/tests/unit/transaction-allocation-editor.test.tsx`.
**Scope:** medium. **Depends:** 4, 7.

**Interface:** controlled string/row values and fixed validation states; scoped
reference data/loading/failure props from workspace; callbacks describe explicit
user changes only. Stable client row key is never a backend allocation identity.

- [ ] Red: labeled Single “One category—full amount” coupling, deliberate Split,
  row add/remove focus, exact balance/overage, duplicate exclusion, max100 and
  explicit zero-clear action. Switching direction preserves all incompatible
  text/rows until fixed. Single/Split conversion cannot silently discard money.
  Separate explicit full-Unclassified and fill-remainder actions require a valid
  actual fallback and positive remainder; no passive autofill.
- [ ] Red references: inactive baseline Category/amount and method are displayed
  honestly and can stay only under approved retention rules; malformed/missing
  fallback does not block a complete ordinary set. Category failure keeps every
  draft field and blocks positive Save, then recovers without resetting. Payment
  failure/empty list has distinct copy; null stays available, Cash is optional,
  duplicate card labels keep distinct IDs and use only safe masked descriptors.
- [ ] Implement native labeled selects and semantic row controls with errors
  attached by `aria-describedby`; one polite balance announcement on blur/row
  actions/submit (not each digit), keyboard focus
  after changes and no color-only error. Preserve server ordering. No manager,
  inline creation, card secrets, inferred Cash or category repair.

```sh
pnpm --filter frontend test -- tests/unit/transaction-selectors.test.tsx tests/unit/transaction-allocation-editor.test.tsx tests/unit/transaction-references.test.ts
git add -- frontend/features/transactions/reference-selectors.tsx frontend/features/transactions/allocation-editor.tsx frontend/tests/unit/transaction-selectors.test.tsx frontend/tests/unit/transaction-allocation-editor.test.tsx
git commit -m "feat: add exact allocation and reference controls"
```

## Task 9 — Shared create/edit form over the owned draft

**Files:** new `frontend/features/transactions/transaction-form.tsx`,
`frontend/tests/unit/transaction-form.test.tsx`.
**Scope:** medium behavior, two files. **Depends:** 6–8.

**Interface:** one form for create or edit uses installed React Hook Form with
string fields, explicit parsers and workspace-owned state/attempts. No resolver
dependency, second draft owner or auth-object keyed remount. Hidden advanced fields
remain registered; baseline is separate from editable values.

- [ ] Red: visible outflow/Purchase and ledger currency/date defaults; blank amount,
  category/counterparty/notes/instant; primary merchant/source by direction and
  preserved secondary advanced field. Direction-kind incompatibility is explicit.
  Numeric input is text plus decimal inputMode. Test errors, Unicode/length limits,
  optional aware timestamp, maximum money and zero. No notes or timestamp autofill.
- [ ] Red: create sends complete exact allocation set; edit initializes from fresh
  Detail, metadata-only omits allocations, no-op saves make no call, nullable clear
  sends null, replacement sends complete reviewed set. Category failure blocks
  positive submit without wiping any field. Dirty form survives lookup refresh
  and token rotation. Disabled role/pending/locked states cannot call request.
- [ ] Implement error summary focus plus linked inline errors, progressive fields,
  exact displayed normalization, submit latch and successful current-attempt result.
  State is editing/submitting/succeeded/definite-rejection/uncertain; preserve
  input on failure. Do not reset in an effect when an auth or lookup object changes.
  “Load latest saved version” is explicit and confirms replacement if dirty.
  Advanced-field errors expand that section. Notes help asks users not to enter
  full card/account credentials or secrets; it makes no universal DLP promise.

```sh
pnpm --filter frontend test -- tests/unit/transaction-form.test.tsx tests/unit/transaction-draft.test.ts tests/unit/transaction-workspace.test.tsx
git add -- frontend/features/transactions/transaction-form.tsx frontend/tests/unit/transaction-form.test.tsx
git commit -m "feat: build shared manual transaction form"
```

**Checkpoint C:** run Tasks 7–9 suites, frontend lint/typecheck and inspect keyboard
semantics in component tests. Money/classification data must remain present after
all tested failures. Do not add a new UI package to bypass native controls.

## Task 10 — Basic history over the accepted cursor contract

**Files:** new `frontend/features/transactions/history.tsx`,
`frontend/tests/unit/transaction-history.test.tsx`; extend
`frontend/features/transactions/workspace.tsx` only for history actions.
**Scope:** medium. **Depends:** 3, 6.

**Interface:** the shared `TransactionHistory` renders the workspace's single
summary page as mobile cards/desktop table. It calls explicit refresh/next/previous/
newest actions, retaining only prior page-start cursors and the displayed page.
There is no filter state/component, arbitrary query object or appended record cache.

- [ ] Red: loading/empty/error/ready, active versus voided/transfer labels, exact
  code-plus-four-decimal money, escaped long names, no inferred Summary Category
  or allocation balance. >50 records, null next cursor, previous/newest, failed
  cursor with explicit start-over, refresh reset, ledger reset and same-scope
  out-of-order responses. A successful mutation resets to newest without injecting
  its row at an incorrect position; backdated saved Detail remains reachable.
- [ ] Implement fixed `status=all`, `limit=50`, opaque cursor forwarding with
  explicit no-store. No cursor decode, navigation query/hash/history state or
  persisted position. Explain pages may change under concurrent writes and offer
  Refresh. A failed page read cannot clear/overwrite a draft or uncertainty flag.
- [ ] Green role-aware actions and semantic headings/table headers/links. Do not
  hide voided transactions or add totals, search, advanced filters or PEI-026 tests.

```sh
pnpm --filter frontend test -- tests/unit/transaction-history.test.tsx tests/unit/transaction-workspace.test.tsx tests/unit/transaction-api.test.ts
git add -- frontend/features/transactions/history.tsx frontend/tests/unit/transaction-history.test.tsx frontend/features/transactions/workspace.tsx
git commit -m "feat: add basic transaction history and cursor navigation"
```

## Task 11 — Actual Detail, historical states and deliberate void

**Files:** new `frontend/features/transactions/detail.tsx`,
`frontend/tests/unit/transaction-detail.test.tsx`; extend
`frontend/features/transactions/workspace.tsx` for detail/void actions.
**Scope:** medium. **Depends:** 6, 7, 10.

**Interface:** `TransactionDetailView` reads actual Detail, with dictionary labels
clearly current rather than historical snapshots. Edit entry fetches fresh Detail;
viewing another record is not permission to replace the workspace's draft. Void
uses one latched bodyless request and current-owner result.

- [ ] Red: confirmed/voided, inactive/missing category/method references, valid
  and deficient legacy allocations, >100 readable rows, zero, both counterparty
  fields, exact timestamp and escaped multiline notes. Explain unavailable
  reference/state safely; no fictional labels, row IDs, provenance or receipt badge.
  GET state conflict is needs-attention, not an invented repair form.
- [ ] Implement viewer read-only and editor/owner actions. Void confirmation names
  preservation/no restore, starts on Cancel, preserves all historical values and
  re-renders returned status. Repeat click cannot repeat request; uncertain void
  offers explicit latest GET, then fresh confirmation if still confirmed.
- [ ] Red/green stale detail and void success/error after route/scope change;
  404 non-disclosure, 409 voided edit recovery, and uncertain PATCH latest-version
  review. Fetching latest never silently replaces a dirty draft. Do not poll,
  use updated_at as a version or promise concurrent-edit protection.

```sh
pnpm --filter frontend test -- tests/unit/transaction-detail.test.tsx tests/unit/transaction-dialog.test.tsx tests/unit/transaction-workspace.test.tsx
git add -- frontend/features/transactions/detail.tsx frontend/tests/unit/transaction-detail.test.tsx frontend/features/transactions/workspace.tsx
git commit -m "feat: add transaction detail and deliberate void"
```

## Task 12 — Mount the shared workspace and wire thin private routes

**Modify:** `frontend/app/layout.tsx`, `frontend/app/page.tsx`,
`frontend/app/auth-view.tsx`, `frontend/app/globals.css`, `frontend/proxy.ts`,
`frontend/tests/unit/home.test.tsx`, `frontend/tests/unit/auth-view.test.tsx`.
**New:** `frontend/app/transactions/layout.tsx`,
`frontend/app/transactions/page.tsx`, `frontend/app/transactions/new/page.tsx`,
`frontend/app/transactions/[id]/page.tsx`,
`frontend/app/transactions/[id]/edit/page.tsx`,
`frontend/tests/unit/transaction-routes.test.tsx`.
**Depends:** 9–11. This file-count exception is one wiring slice: five thin route
shells plus their existing root/CSP callers. Keep feature logic in completed components.

**Interface:** mount one workspace under root AuthProvider above route changes.
AuthView accepts protected children/home ledger actions while preserving the
existing login and recovery UI, headings and sign-out. Route parameters are
validated before a scoped API request; a UUID route never supplies ledger authority.

- [ ] Red: authenticated home still lists every `/me` ledger in server order;
  one membership can auto-select, multiple require a named existing card/action,
  never first/Personal/owner inference. Deep link without selected ledger presents
  chooser; no UUID or financial state in persistent selection. Viewer can inspect
  but cannot open an enabled save/void action. Back/forward/direct entry render the
  correct page without creating a second workspace or resetting an uncertain draft.
- [ ] Mount only neutral server shells; root/financial route segments remain
  force-dynamic, with generic metadata and no private RSC props. Preserve root
  `AuthView` default behavior for predecessor consumers; avoid nested `<main>` or
  duplicate login/sign-out rendering. Extend CSP matcher explicitly with
  `/transactions/:path*`; keep provider destinations and production no-unsafe-eval.
- [ ] Add minimal existing-style CSS for mobile capture, desktop/table/cards,
  wrapped long text, labels, visible focus, disabled/error/help and 320px reflow.
  Keep targets at least 44×44 CSS px, desktop form near 48rem maximum, exact money
  unellipsized, and only the visible history representation accessible/tabbable.
  No custom UI system, animation dependency or visual redesign. Update only
  obsolete predecessor assertions caused by approved ledger actions; retain auth,
  neutral shell and membership safety assertions.

```sh
pnpm --filter frontend test -- tests/unit/transaction-routes.test.tsx tests/unit/home.test.tsx tests/unit/auth-view.test.tsx tests/unit/transaction-workspace.test.tsx
make check-frontend
git add -- frontend/app/layout.tsx frontend/app/page.tsx frontend/app/auth-view.tsx frontend/app/globals.css frontend/proxy.ts frontend/app/transactions/layout.tsx frontend/app/transactions/page.tsx frontend/app/transactions/new/page.tsx 'frontend/app/transactions/[id]/page.tsx' 'frontend/app/transactions/[id]/edit/page.tsx' frontend/tests/unit/transaction-routes.test.tsx frontend/tests/unit/home.test.tsx frontend/tests/unit/auth-view.test.tsx
git commit -m "feat: connect manual entry routes to the protected shell"
```

**Checkpoint D:** first complete navigable feature. Build must pass with the current
nonce CSP. Check direct route entry and a create→history→detail→edit→void path using
synthetic data after browser support is available. No private state may enter
server output. A feature-only happy path does not establish auth regression safety.

## Task 13 — Integrate uncertainty, reference recovery and safe navigation

**Modify:** `frontend/features/transactions/workspace.tsx`,
`frontend/features/transactions/transaction-form.tsx`,
`frontend/features/transactions/detail.tsx`.
**New:** `frontend/tests/unit/transaction-recovery.test.tsx`.
**Scope:** medium. **Depends:** 12. This finishes cross-component behavior against
the state model already tested in Task 6, rather than adding another error/state layer.

- [ ] Red: actual component tree gets uncertain create after each cancellation,
  transport/contract failure, 500 and every 503; exact draft/flag survives history,
  next/previous/newest/refresh, candidate detail and return. No read adopts a match,
  discards the draft or calls POST. Default Save stays blocked in uncertainty;
  “Save as another transaction” opens Cancel-first duplicate warning before one
  new deliberate attempt. Editing uncertainty must not silently erase the warning
  about the submitted attempt; preserve the submitted values for review.
- [ ] Red: navigate away while submitting, late success clears only its matching
  still-owned draft and cannot pull navigation back; late account/error cannot
  publish anything. Dirty/uncertain discard warns; pending discard warns commit
  can still finish. Client route navigation among inspection pages is safe; actions
  that replace a draft/ledger require confirmation. Native beforeunload warning is
  best effort and removed on cleanup; reload/tab closure has no recovery guarantee.
- [ ] Implement fixed status/code recovery from design §11. 401 locks private
  results and offers existing Sign out/Sign in with draft-loss warning, no new
  refresh authority; 403 disables mutations while preserving safe same-scope draft;
  unavailable ledger scope hides/purges without guessing foreign existence. Generic
  item/reference404 does not identify which exists. Reference failures retain text;
  positive Save stays blocked until a successful current-scope Category validation.
  GET 503 uses bounded cooldown; no mutation cooldown action implies replay.
- [ ] Green uncertain PATCH/void explicit GET review and stale-422 recovery,
  sign-out clears before coordinator action without a delaying dialog, and safe
  restoration fetches fresh references without resetting dirty fields. Any owned
  mutation success restarts history from newest; no auto reconciliation by values.

```sh
pnpm --filter frontend test -- tests/unit/transaction-recovery.test.tsx tests/unit/transaction-form.test.tsx tests/unit/transaction-detail.test.tsx tests/unit/transaction-workspace.test.tsx
git add -- frontend/features/transactions/workspace.tsx frontend/features/transactions/transaction-form.tsx frontend/features/transactions/detail.tsx frontend/tests/unit/transaction-recovery.test.tsx
git commit -m "feat: preserve uncertain manual saves through recovery"
```

## Task 14 — Production-browser journeys with mocked financial resources

**New:** `frontend/tests/e2e/transaction-support.ts`,
`frontend/tests/e2e/transactions.spec.ts`.
**Modify only where new shell behavior requires:**
`frontend/tests/e2e/auth.spec.ts`, `frontend/tests/e2e/shell.spec.ts`.
**Scope:** medium. **Depends:** 13.

**Interface:** test-only resource routes over existing `provider`, `mockMe`, `gate`,
`login`, `observeErrors`, safe `test/expect`. Synthetic fixtures and counted writes
remain in memory. This suite is explicitly **mocked UI evidence**; it cannot prove
PostgreSQL persistence, JWT validation or definitive mutation rollback.

- [ ] Red/green on both existing Chromium projects: login→choose ledger→purchase
  create→history→detail→metadata edit→split edit→void→preserved history/detail.
  Exercise income/kinds, exact maximum/four places, zero, full/remainder fallback,
  incompatible direction retention, inactive references, Cash/card/null/zero methods,
  >50 history records, role UI and no filters. Assert request DTOs safely as booleans.
- [ ] Deterministically gate account change, two-tab logout, refresh/expiry,
  read/error order and pending mutations. Cover Category initial and refresh
  failures with recovery, every uncertain-create inspection action and deliberate
  resend, malformed responses and malicious error bodies. Assert counted requests
  and absence of old-account content after invalidation, not only aborted network.
- [ ] Prove production CSP on direct/linked routes, neutral HTML/RSC, exact no-store
  requests, absence of payloads/cursors in navigation URL/history state/storage/
  console/page errors, keyboard/dialog focus, mobile and desktop controls. Test
  320px/360px phone, 768px tablet, 1440px desktop, long strings and reduced motion
  in addition to project
  defaults; inspect visual reflow live, never retain authenticated screenshots.
  Capture no DOM/locator dump in custom diagnostics. Preserve auth predecessor tests.

Use the documented synthetic public build settings, not a private `.env`:

```sh
export NEXT_PUBLIC_SUPABASE_URL=https://synthetic.supabase.co
export NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=sb_publishable_synthetic_test_only
export PEI_BACKEND_ORIGIN=http://127.0.0.1:8103
export NEXT_TELEMETRY_DISABLED=1
pnpm --filter frontend build
pnpm --filter frontend exec playwright test tests/e2e/transactions.spec.ts
pnpm --filter frontend test:e2e
git add -- frontend/tests/e2e/transaction-support.ts frontend/tests/e2e/transactions.spec.ts frontend/tests/e2e/auth.spec.ts frontend/tests/e2e/shell.spec.ts
git commit -m "test: cover manual entry browser journeys"
```

Stage only changed listed files. Avoid repeated complete builds once the same
source is validated; a subsequent source/build-origin change requires rebuilding.
Missing installed browsers/configuration blocks this gate, never becomes a skip.

## Task 15 — Private real-backend acceptance harness with exact ownership

**New:** `backend/tests/frontend_transaction_support.py`,
`backend/tests/test_frontend_transaction_support.py`,
`backend/tests/frontend_transaction_e2e.py`,
`frontend/playwright.transactions.config.ts`.
**Modify:** `frontend/playwright.backend.config.ts`.
**Scope:** focused test infrastructure, five files. **Depends:** 3, prior support
source inspection; consumed by 16. No production backend files or routes change.

**Interfaces and concrete test wiring:**

- `FinancialBrowserSetup` is a redacted test fixture object. Like
  `transaction_api_setup`, its fixture takes only `request`, privately obtains
  dependencies, and unwinds setup/cleanup frames before fixed failure messages.
  It owns the real server lifetime, independent observer engine, TenantScenario,
  AggregateOwnership, Methods, synthetic actor fixtures, gates and artifacts.
- A test-only ASGI wrapper around `create_app` observes write operations with
  `observe_mutation(app.state.provisioning_engine)` after lifespan startup. It
  correlates exact known test bearer/ledger/operation expectations to the owned
  actor, without replacing identity verification or injecting LedgerAccess. Set
  `expect_identity` before invoking the actual app; ContextVar propagation into
  the actual threadpool and exact engine/Connection/root commit must be proven.
  Do not use the observer engine in place of the application's mutation engine.
- The wrapper records completed witnesses, not request bodies/SQL/response payloads.
  Reconcile acknowledged witnesses through `AggregateOwnership.reconcile_batch`
  and an independent database observer after workers finish. Keep raw tokens only
  inside the private fixture/control closure. Unknown actors/paths cannot be adopted.
- For deterministic browser checkpoints and same-token role/reference races,
  expose a narrow **test-instance-only** control path with fixed case/action names
  and an owner-only control secret from the private fixture. Playwright's Node
  request context calls it; application UI never knows the path, secret or fixture.
  Actions are predeclared owned-fixture transitions, gate releases and safe
  boolean/count observations, not arbitrary SQL/ID mutation. Confirm production
  `create_app` has none of these paths or controls. This is test instrumentation,
  not authorization evidence or a new product API.

- [ ] Red harness tests: real app engine/threadpool witness correlation, one
  acknowledged create and independent observation; rollback/unstarted operations
  confer no ownership; matching fields, response UUID or correlation ID alone
  cannot adopt rows; delayed/cancelled request cannot release hooks/cleanup while
  worker still runs. Reuse accepted witness semantics without patching their checks.
- [ ] Build from existing `create_app`, signed RS256 `token_for`, actual verifier
  and mock JWKS transport. Each viewport gets owned A/B/shared roles, scoped
  categories/system fallback, Cash/card/empty-method ledgers, inactive/legacy
  records and >50 history rows. Use exact-key setup ownership and acknowledged
  mutations for seed data; preserve unrelated rows and full eight-table equality
  on rejected writes. No real receipts or external hosted provider credentials.
- [ ] Use `run_acceptance_command` for build/browser children; fixture mode 0600,
  private temp directory, readiness event, access logs off, safe output only.
  Release gates, join workers, remove listeners/wrappers, reconcile then exact
  cleanup. `finally` removes fixtures/artifacts and shuts down only owned processes
  even on failure/interruption. Ambiguous commit acknowledgement belongs only in
  an exclusively owned disposable DB and never grants row cleanup rights.
- [ ] Keep test discovery separate: financial config extends existing production
  Playwright policy and sets `testDir: "./tests/backend"`,
  `testMatch: "transactions-backend.spec.ts"`; existing backend config gets only
  `testMatch: "auth-backend.spec.ts"`. This is necessary once the shared directory
  gains financial tests: the old auth-only fixture must not collect them. No
  new package script/env for application code or weakened artifact policy.

Focused red/green (guarded fresh DB; never print its URL):

```sh
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_frontend_transaction_support.py -q
make lint-backend
make typecheck-backend
git add -- backend/tests/frontend_transaction_support.py backend/tests/test_frontend_transaction_support.py backend/tests/frontend_transaction_e2e.py frontend/playwright.transactions.config.ts frontend/playwright.backend.config.ts
git commit -m "test: add owned financial browser acceptance harness"
```

The new explicit runner fails fast if DB/config/browser prerequisites are absent;
it is named outside `test_*.py` discovery and runs separately in Tasks 16/18.
Do not execute it before Task 16 adds its actual browser spec. The ordinary helper
suite remains collected in full backend regression. This task does not claim
acceptance before real feature cases exist.

**Checkpoint E:** review mocked-versus-real boundaries and cleanup ownership before
using browser writes. A lost HTTP response after an acknowledged commit is the
required UI uncertainty test; it is distinct from ambiguous database commit.
Stop if correct tests would need fixture identity overrides, source API changes,
cleanup by matching values or retained private artifacts.

## Task 16 — Real PostgreSQL/JWT/proxy financial browser acceptance

**New:** `frontend/tests/backend/transactions-backend.spec.ts`.
**Extend:** `backend/tests/frontend_transaction_e2e.py`,
`backend/tests/frontend_transaction_support.py` for the fixed cases below.
**Scope:** medium. **Depends:** 14, 15.

**Interface:** read the private fixture in Node with fixed parse-failure copy; use
existing SDK provider HTTP mock with real signed fixture tokens. All financial
and reference requests traverse production Next rewrite → actual FastAPI verifier
→ fresh membership checks → PostgreSQL. Browser transport gates may fetch the
actual response and then drop/delay/corrupt delivery; they cannot fake the commit.

- [ ] Red/green real purchase→history→detail→metadata edit→split edit→void on both
  projects, with independent persisted exact values/allocation sets/audit/provenance
  checks and no-store for all five operations plus both reference lists. Include
  exact maximum/precision, zero/empty, incompatible scope, explicit fallback,
  inactive equal-pair retention and changed inactive rejection, methods and legacy
  readable/correctable/voidable states. UI error assertions use fixed safe copy.
- [ ] Prove owner/editor allowed and viewer denied writes, including tampered UI
  role metadata while the real JWT/membership remains viewer. Exercise foreign
  ledger paths, parent IDs and selected Category/method IDs versus missing controls
  without revealing existence; every definite denial has complete financial state
  equality. Mutate/revoke an owned membership between requests using the test-only
  control and prove the same token's next operation sees the new authority.
- [ ] Real create commits, independent observer confirms exact operation-owned
  keys/one create, then drop or corrupt its HTTP response. The UI must become
  uncertain. History/paging/refresh/candidate Detail/return preserves exact draft
  and flag with zero additional creates. Explicit confirmed resend yields a
  second distinct creation and its own witness. No amount/date/name matching
  decides receipt or cleanup. Test lost/late success and late error ownership
  separately; navigate away and account-switch before response release.
- [ ] Prove metadata-only PATCH omits allocations and preserves hidden provenance;
  full-set change preserves identical pairs. Exercise concurrent void/stale
  financial PATCH safe rejection and latest review, no timestamp/version promise.
  Basic cursors use only fixed accepted API queries; browser URL/history state
  never holds them. Check >50 continuation/Previous/Newest and ledger switch.
  Preserve old-account absence, neutral HTML/RSC, token storage exception only,
  no automatic replay on refresh/focus/remount/double input.

The pytest runner builds Next with its private ephemeral backend origin and calls
only the financial Playwright config. Do **not** call Playwright directly without
that live owned fixture. Run each entry point independently with a fresh guarded
DB context (the existing fixture's successful downgrade restores empty schema):

```sh
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/frontend_transaction_e2e.py -q
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/frontend_session_e2e.py -q
git add -- frontend/tests/backend/transactions-backend.spec.ts backend/tests/frontend_transaction_e2e.py backend/tests/frontend_transaction_support.py
git commit -m "test: prove manual entry through real authenticated backend"
```

Required count/status output is sanitized. Never append either explicit file to
`pytest backend/tests` and assume combined coverage: the predecessor documented
pinned-pytest selection behavior requires separate invocations.

## Task 17 — Native failures, privacy artifacts and cleanup controls

**New:** `backend/tests/frontend_transaction_privacy_control.py`,
`backend/tests/test_frontend_transaction_privacy.py`,
`frontend/tests/privacy/transaction-failures.spec.ts`,
`frontend/playwright.transactions-privacy.config.ts`.
**Modify:** `frontend/playwright.privacy.config.ts`.
**Scope:** medium, five files. **Depends:** 14–16. Reuse the existing safe reporter,
`assert_browser_artifacts_private`, process owner and private test/fixture helpers.
The separate privacy config matches only the financial failure spec; the existing
auth privacy config must add `testMatch: "failures.spec.ts"` so its runner's
expected six failures remain unchanged. Both configs keep `webServer: undefined`;
these controls use synthetic test content, not a private production screenshot.

- [ ] Build parent controls around deliberately failing child tests using fixed
  harmless case IDs. Inject private financial/profile/card/token/cursor/URL/DB
  sentinels in validation, DOM, route callback, async error, setup and teardown
  failures. Native browser failures must stay failures; safe reporter output
  cannot substitute for inspecting the actual output tree. Trace/video/screenshot/
  HAR/storageState/HTML reports remain disabled and `preserveOutput: never` stays.
- [ ] Exercise native pytest long/full traceback, `--showlocals`, captured stdout/
  stderr and JUnit in owner-only temporary storage. Cover fixture construction,
  operation observation/commit, reconciliation, cleanup, scanner failure and
  interruption. Sensitive frames/exception chains unwind before fixed failures;
  complete redacted objects keep equality semantics, and both logging buffers
  are cleared. Skip/cancel/SystemExit are not converted into a passing result.
- [ ] Parent scans every generated artifact and captured output for private
  sentinels, deleting in finally on pass/fail/callback/teardown/scanner failure.
  Browser output permits only existing structurally verified `.last-run.json`;
  reject unknown files/symlinks even when console is safe. Test-owned credential
  fixture files are temporary inputs, separately permission-checked and deleted,
  never retained reports. Scanner errors never print needles or payload paths.
- [ ] Prove controls' sensitivity: baseline passes; the deliberate disclosure/
  retained-artifact or suppressed-failure defect is detected; restored code passes.
  Use test-only controls or a disposable copied source tree, never mutate the
  working source without exact byte restoration. Test timeout/detached-process
  cleanup and preserve an unrelated process/resource. Reuse existing ownership
  tests rather than building a second process/DB cleanup framework.

```sh
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_frontend_transaction_privacy.py backend/tests/test_browser_artifacts.py backend/tests/test_acceptance_process.py -q
make lint-backend
make typecheck-backend
pnpm --filter frontend typecheck
git add -- backend/tests/frontend_transaction_privacy_control.py backend/tests/test_frontend_transaction_privacy.py frontend/tests/privacy/transaction-failures.spec.ts frontend/playwright.transactions-privacy.config.ts frontend/playwright.privacy.config.ts
git commit -m "test: enforce financial browser failure privacy"
```

Use the wrapper to run intentional failures, not the raw child command as an
ordinary passing CI test. Green parent means the child truly failed for the
intended case, retained no private artifacts and cleaned its owned resources.

## Task 18 — Final gates, accessibility review and recorded evidence

**New:** `docs/testing/manual-entry.md`, `docs/validation/pei-025.md`.
**Scope:** documentation plus acceptance; **depends:** all tasks. Update implementation
checkmarks/evidence only after actual results. Keep approved design, authority docs,
ADRs, package manifests and lockfiles unchanged unless separately authorized.

- [ ] Run final gates below on the final source. Resolve failures within scope,
  rerunning affected tests and broad gates when fixes justify it. Record exact
  SHA/status, command, pass/fail/count, zero skips/xfails, configuration class,
  viewport and source restoration. Never copy financial values, identifiers,
  cursor URLs, tokens, SQL, DSNs, raw failure reports or screenshots into evidence.
- [ ] Manual live synthetic-browser review: keyboard-only complete journey and
  dialog Cancel/Escape/focus restoration; labeled errors and focus after failed
  Save/row add/remove; screen-reader landmarks/labels/error/balance announcements;
  desktop/mobile controls, 320px and 200% zoom/reflow, 360px phone, 768px tablet,
  1440px desktop, long text and
  reduced motion. Use existing computer-use access without retaining authenticated
  captures. If required assistive-tech review cannot be performed, record a gate
  blocker; automated semantic assertions do not substitute for that evidence.
- [ ] Author guide documents run/setup/cleanup, separate real and mocked suites,
  safe privacy-control execution, exact money/date/reference rules, uncertain
  create inspection/resend, minimal PATCH/void, session/draft lifetime and known
  last-writer limitation. Evidence distinguishes Pixel7 emulation from real
  device, mock provider/JWKS from live hosted Supabase, and UI acceptance from
  production/deployment certification. No unrun count copied from predecessor.
- [ ] Review only approved scope: no filter UI, report/evidence/itemization/bank/
  reimbursement linking/paired transfer/manager/offline drafts or PEI-026 work.
  Inspect diff and final status; provide exact changed files, tests and limitations
  for CONTROL review. Stop after handoff; no merge, push or next ticket implied.

### Exact final command sequence

Preconditions: installed locked dependencies/browser; synthetic public Next
settings; dedicated empty guarded local PostgreSQL test DB supplied securely via
`PEI_TEST_DATABASE_URL`. Never echo it. The DB fixtures perform their existing
migrate/downgrade lifecycle only during later authorized testing. If cleanup fails,
stop and inspect ownership before another invocation; do not blindly drop tables.

```sh
uv lock --check
make lint-backend
make typecheck-backend
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests -q
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/frontend_session_e2e.py -q
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/frontend_transaction_e2e.py -q
```

These are three separate pytest invocations, all with zero skips/xfails and the
proper fresh guarded DB context. The full directory run includes predecessor
transaction filter/cursor, allocation, privacy and security regressions plus new
collected harness/privacy tests; the two explicit browser runners remain mandatory.

The real runners built Next with ephemeral upstreams. Rebuild with ordinary
synthetic settings before the ordinary browser suite, even if source did not change:

```sh
export NEXT_PUBLIC_SUPABASE_URL=https://synthetic.supabase.co
export NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=sb_publishable_synthetic_test_only
export PEI_BACKEND_ORIGIN=http://127.0.0.1:8103
export NEXT_TELEMETRY_DISABLED=1
make check-frontend
pnpm --filter frontend test:e2e
git diff --check
git status --short --untracked-files=all
git diff --stat
shasum -a 256 docs/superpowers/specs/2026-10-08-pei-025-manual-entry-ui-design.md
```

`make check-frontend` runs installed lint, strict typecheck, all Vitest units and
production build. Ordinary Playwright then covers existing auth/shell and new
mocked financial journeys on both projects. Test counts and full pass status are
acceptance evidence; no arbitrary coverage percentage or duplicated build gate.

```sh
git add -- docs/testing/manual-entry.md docs/validation/pei-025.md
git commit -m "docs: record manual entry behavior and acceptance"
```

## Acceptance traceability and stop conditions

| Approved obligation / design decision | Implementation tasks | Required proof |
|---|---|---|
| 1: navigation and page-based create/edit | 6, 9–14 | Shared routes and one draft; complete create/read/edit/void journeys in both viewports |
| 2: form layout/defaults | 4, 9, 14 | Verified ledger-zone date and explicit fallback, independent exact timestamp, visible direction/currency, no invented fields |
| 3: exact money | 1, 4, 8–9, 16 | Exact max/precision/zero/under-over and strict wire strings; real persisted equality |
| 4: allocation/Unclassified strategy | 4, 8–9, 16 | Single full amount, deliberate Split/full fallback/remainder/zero clear; no silent rescaling |
| 5: direction/kind changes | 4, 8–9, 14 | Actual compatibility matrix; incompatible row text retained until explicit correction |
| 6: Categories/inactive history | 2, 4, 8–9, 13, 16 | Inactive pair retention; every positive edit blocked on Category failure; legacy display/repair and no draft loss |
| 7: optional payment method | 4, 8, 16 | Active cash/card/null, no-method ledger, unchanged inactive retention and actual backend denial |
| 8: basic history/Detail and deferred filters | 10–12, 14, 16 | Real summary/detail, fixed all-status 50-row cursors; no filters; PEI-026 extends same implementation |
| 9: PATCH dirty-state serialization | 4, 9, 11, 16 | Legacy omission, full-set changes, null clears, no-op/provenance and explicit latest review; no version claim |
| 10: session/draft lifecycle | 5–6, 12–16 | Synchronous invalidation, batched transitions, explicit membership selection, safe locked retention and no stale publication |
| 11: uncertain POST UX | 3, 6, 9, 13–16 | No replay, full inspection preservation, deliberate resend and real committed-then-lost proof |
| 12: mobile/accessibility | 7–14, 18 | Semantic controls, 44px targets, keyboard/focus/live announcements, viewport/reflow and manual screen-reader review |
| 13: small component/API architecture | 2–12 | One root/request facade/workspace, no dependency or backend product changes |
| 14: security/privacy | 3, 5–6, 12, 14–17 | Real JWT/role/tenant denials, no-store/CSP, URL/history privacy, native failure artifact controls |
| 15: measurable acceptance | 14–18 | Full zero-skip backend, separate auth and financial real runners, frontend gates, browser/manual review |
| 16: exclusions | Every task, final diff | No PEI-026 filters or later feature implementation |

Decision numbers are indexes into the approved design §17; the detailed design
and CONTROL rulings govern if a row's shorthand is less specific. No architecture
question is reopened by this plan. Exact proposed helper names may be adjusted
locally if their contracts, file scope and tests stay the same; semantic departures
require a reviewed plan/ADR proposal rather than silent simplification.

Stop implementation and report concrete evidence if:

- Baseline/design changes unexpectedly, auth bridge cannot invalidate before
  publication, or correct behavior would require a second auth coordinator,
  credential exposure, domain persistence or new dependencies.
- A contract mismatch would require changing authoritative financial/API behavior,
  production backend/schema/infra, broadened query/privacy policy or any filter UI.
- Required installed tools, empty guarded PostgreSQL, browser projects or manual
  accessibility review are unavailable. Missing prerequisites block acceptance;
  they do not justify skips, fake backend evidence or a lowered gate.
- Lost-response tests cannot prove acknowledged operation ownership independently,
  a worker/hook remains active at cleanup, or cleanup would touch unowned resources.
  Ambiguous commit is not permission to adopt/delete matching records.
- Required diagnostics would retain private artifacts or a privacy control passes
  by suppressing genuine failure. Preserve safe failure status and fix the boundary.

No blocking design question is known at plan delivery. Implementation/environment
readiness has not been exercised. Inherited limitations stay explicit: no server
idempotency or stale-edit versioning, memory-only drafts can disappear on reload,
Chromium/mobile emulation is not cross-browser/real-device certification, live
hosted Supabase and deployment checks remain outstanding. The predecessor's
recorded dependency advisories/review date are historical evidence, not a current
audit; no security-clean claim or dependency change is made here.

## Plan-only delivery verification

This plan was prepared from source/document inspection only. At handoff verify
HEAD/branch unchanged, no tracked/staged diff, exactly the approved design plus
this plan untracked, and the design hash above unchanged. Runtime tests, builds,
migrations, installs, commits, merges and pushes are intentionally unexecuted.
Return the path, exact status, task order/count, gates and blockers to CONTROL,
then await review and implementation authorization.

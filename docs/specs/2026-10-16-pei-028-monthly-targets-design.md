# PEI-028 — Monthly Reference Targets Design

Date: 2026-10-16. Status: **Written design and implementation plan approved; execution beginning with T1 independent-test preparation; not implemented or validated.**

Independent Sol/high review of `d90e59a..cee1024` found no actionable findings.
After reviewing the linked design and discussing later reimbursement limitations,
the human said “Ok this may be a future problem. Let’s keep going and discuss it
when problem aroses”. This approves the target-only design for planning. The
[written implementation plan](../plans/2026-10-16-pei-028-monthly-targets.md) was
subsequently explicitly “Approved” by the human at
`74a660b451eedaf12c2c6df1ee13b2ccf161f117`. Execution begins with T1 independent-test
preparation; no task or validation is complete. Partial/advance and
multi-month reimbursement rules must be designed before future comparisons;
they are not guessed or implemented here.

## 1. Intent and approval boundary

Save an optional monthly reference target for an authorized ledger and currency.
The human chose to wait before comparisons, then explicitly authorized continuing
the design after hearing that adjusted personal spending reflects linked refunds
and reimbursements. That initially authorized this written proposal, not its technical
defaults, an implementation plan, code, a migration or ticket acceptance. That
initial drafting boundary is historical; written-design approval permitted
planning only. Subsequent written-plan approval above begins execution, not
functional acceptance.

No target-versus-actual, difference, remaining amount, percentage, scoring,
progress bar or comparison placeholder is included. Gross cash outflows are not
personal cost. DESIGN §§22–23/42 and V1 §§22–23 retain their eventual adjusted
spending and comparison requirements; [ADR-0011](../../adr/0011-pei-028-target-only-staging.md)
records this staging explicitly. PEI-027's report endpoint, schemas, formulas and
UI stay unchanged. No category targets, carry-forward, FX/cross-currency total,
trend, AI, export, Go, new dependency/infrastructure or unrelated refactor.

Source inspected: `d90e59ab5b9d84f772d9d54bcc12d0ddb5e87fa5`. Authorities:
[AGENTS](../../../AGENTS.md), [start here](../../../CODEX_START_HERE.md),
[DESIGN](../../../DESIGN.md) §§22–23, 42, 55;
[V1 specification](../../../V1_ENGINEERING_SPEC.md) §§4, 6.5, 22–23;
[SECURITY](../../../SECURITY.md), including §20;
[PEI-028](../../../IMPLEMENTATION_PLAN.md#pei-028-monthly-targets).
The [approved neutral/pastel direction](../../design/2026-10-16-approved-visual-direction.md)
applies. The contracts below are the approved written design; no
implementation or runtime guarantee is established by that approval.

## 2. User experience and alternatives

Use a dedicated authenticated `/targets` view, linked as **Targets** from the
existing Home/Transactions/Reports navigation and using the existing AuthView,
AppHeader and workspace ledger selection. Include `/targets/:path*` in the
existing nonce/CSP proxy matcher and its exact-inventory regression; do not alter
CSP directives or auth configuration. This is a proposed future route, not a
route added by this design change.

The page has a title, short explanation that a target is a reference, a selected
month/currency pair, and one reference editor. Month uses an explicit Apply
action; currency is an explicit three-letter code field with validation, not
inferred from report buckets. Initialize month once per new scope using the
ledger's timezone/current instant and currency using its valid base currency.
Invalid metadata produces a visible selection error, not a browser-timezone,
USD or zero fallback. The user may enter a valid selection explicitly. Do not
automatically roll to another month while the page is open or carry any target.

For that pair, distinguish **No reference set** from **Reference target: 0.0000**.
Show an amount and optional short note, **Set reference** when absent, **Save
changes** when present, and **Clear reference** only for a saved record. Clearing
requires a neutral confirmation explaining that transactions are unchanged.
Viewer membership has readable values and a clear read-only explanation; owner
and editor can write. No disabled comparison columns imply an actual of zero.

Use existing neutral canvas/white surfaces, lavender actions, readable text and
visible focus. Desktop can place selection and editor side by side; mobile is a
single column with 44px minimum controls and no horizontal overflow. Exact money
keeps four fractional places, including currencies normally displayed otherwise.
Use semantic labels, inline errors associated with controls, a focused error
summary on invalid submit, status announcements, and focus restoration after
confirmation. Distinguish loading, empty, saved, zero, rejected, read failure,
uncertain mutation and role denial without color alone. No punitive wording.

Alternatives considered: inline editing on Reports reduces one navigation step
but couples reference writes, dirty drafts and uncertain mutations to a read-only
cash-flow controller. Deferring all target storage until adjusted spending avoids
staging but withholds the reference-only feature the human chose to design.
Recommend the dedicated view: an independent, small write lifecycle, without
duplicating the authenticated shell or changing cash-flow semantics.

## 3. Domain, money and persistence

One optional `MonthlyTarget` per `(ledger_id, month, currency)`. Its month and
currency are immutable after creation; a different identity requires a distinct
explicit create, not a PATCH or automatic clear/recreate. Amount zero is genuine;
no row means absence and an unavailable read means unknown, never zero.

Proposed wire input `target_amount` is a strict ASCII string matching
`(?:0|[1-9][0-9]{0,14})(?:\.[0-9]{1,4})?`, full match. Its exact Decimal value is
0 through `999999999999999.9999`, inclusive. Reject JSON numbers/booleans, signs,
negative zero, whitespace, exponent, grouping, leading zeros, non-finite values,
over-range values and more than four fractional places, including trailing zeros
beyond four. Never round. Canonical output has exactly four fractional digits
and zero `0.0000`. UI treats money as strings, never Number/parseFloat or financial
arithmetic; backend Decimal and a strict typed NUMERIC bind are authoritative.
PostgreSQL raw NUMERIC rounding is not original-input fidelity or an API guarantee.

`month` is exact ASCII `YYYY-MM`, year 0001–9999, month 01–12; normalize to first
day only for storage. No instants, FX, rollover date arithmetic or report-period
inference. Currency full-matches `[A-Z]{3}` and must pass existing public
`transactions.currency.validate_currency` (pinned current/historical ISO catalog,
excluding XTS/XXX); no runtime lookup, lowercase conversion or currency rounding.
Client validation is advisory; backend catalog validation is authoritative.

Retain conceptual nullable notes as one optional short private text field: strict
string or null, trim surrounding whitespace, blank becomes null; nonblank value
at most 500 Unicode code points after trimming. Reject retained Cc controls and
Cs surrogates; no Unicode normalization or markup interpretation. Validate before
binding and render as escaped text, never HTML. No full-text search, attachments,
note history or universal secret/DLP guarantee; the UI discourages sensitive
identifiers. PATCH omission preserves notes; explicit null or blank clears them.

Propose one additive, reviewable Alembic revision following the actual current
head `20261007_0006` (reverify head before authoring; no revision is created here).
Add only the target table and its owned structural constraints/indexes, with:

| Column | Contract |
|---|---|
| `id` | server-generated UUID primary key |
| `ledger_id` | required direct ledger FK, immediate/nondeferrable NO ACTION, never client authority |
| `month` | required DATE, first of month, bounded 0001-01-01 through 9999-12-01 |
| `target_amount` | required NUMERIC(19,4), finite/non-negative and within the exact bound above |
| `currency` | required CHAR(3), exactly three uppercase ASCII letters |
| `notes` | nullable TEXT with nonblank/500-code-point structural bound |
| `created_at`, `updated_at` | required aware UTC timestamps; server statement timestamp on create/actual change |

Name the uniqueness constraint `uq_monthly_targets_ledger_month_currency`.
Its ledger-first index serves the sole selected-pair read; no speculative history
indexes. The app also enforces the stronger original-input/catalog/text rules;
stored CHAR shape alone is not currency membership. No seed, read-time creation,
provisioning repair, existing-data rewrite or backfill. Export the eventual model
from `app.models` so Alembic sees it; none exists in the inspected source.

An explicit user clear deletes only this reference row. It never deletes/voids
transactions or their allocations, evidence, other references or audit records.
Targets are mutable references, not confirmed journal facts; the retained
payload-free audit below records the clear without target-value history. This
supported application action is distinct from destructive migrations and agent
cleanup. Downgrade removes only the new table/owned objects and destroys targets;
it is disposable-test/forward-correction tooling, not recommended production
rollback after use. Preserve all eight predecessor tables and data, including
audit_events; do not remove retained audit events on downgrade.

## 4. Authenticated API contract

Resource prefix `/api/v1/ledgers/{ledger_id}/monthly-targets`. No additional list,
detail, history or report endpoint is needed. Reads are bounded to exactly one
selected pair, so no all-month/all-currency fetch or pagination is introduced.

| Method | Path/query or body | Success |
|---|---|---|
| GET | prefix + `?month=YYYY-MM&currency=USD` | 200 `TargetSelection` |
| POST | prefix; required `month`, `currency`, `target_amount`; optional `notes` default null | 201 `MonthlyTarget` |
| PATCH | prefix + `/{target_id}`; one or both of `target_amount`, `notes` | 200 `MonthlyTarget` |
| DELETE | prefix + `/{target_id}`, empty body | 200 `{"cleared":true}` after commit |

`MonthlyTarget` contains exactly `id`, `month`, `currency`, `target_amount`,
`notes`, `created_at`, `updated_at`. All response fields are required; notes may
be null. IDs are canonical lowercase UUID strings; timestamps are UTC ISO strings
with six fractional places and Z. No ledger/user authority fields.
Backend DTOs are strict/frozen, forbid extra fields, hide validation inputs and
redact repr/str; frontend schemas also reject unknown response fields.
`TargetSelection` contains exactly `month`, `currency`, `target` (MonthlyTarget or
null). It echoes the validated selection; a returned target must match it.
No row returns 200 with target null, not 404. A zero target is a normal object.
DELETE's JSON acknowledgement fits the existing shared client's required JSON
success parser; do not introduce a 204 path that that parser cannot consume.

Every handler declares public `require_ledger_role("viewer")` for GET or
`require_ledger_role("editor")` for mutations; services independently enforce the
same minimum on server-obtained LedgerAccess. Owner is sufficient for both;
viewer cannot mutate. This financial-reference policy matches existing category/
payment methods, not owner-only membership/ledger administration. Resolve real
JWT/current membership on every request; `/me`/client role/valid UUID is not proof.
Use authorized ledger AND target ID for item SELECT/lock/UPDATE/DELETE; no global
lookup then ownership check. Foreign child IDs under an authorized ledger have
the same private 404 as missing/malformed IDs. Nonmember ledger/missing ledger
also use equal private 404; known insufficient members use 403 before item lookup.
Revocation affects the next request; do not promise cancellation of an already
authorized transaction racing a later membership change.

Authorize before raw selection/item/body parsing. GET requires exactly one month
and currency, no other/duplicate keys; query bytes at most 4096 and no body.
POST/PATCH/DELETE permit no query keys. POST/PATCH require application/json and
identity content encoding, count every streamed chunk before appending with a
4096-byte cap; Content-Length is only an early bounded hint. Reject duplicate
JSON keys, non-object/deep/invalid UTF-8/nonstandard JSON, extras and authority
fields. PATCH must be nonempty: amount cannot be null; notes can be null. Supplying
month/currency even unchanged is invalid, not silently ignored. DELETE rejects
the first nonempty body chunk. No input echoed in validation errors or reprs.

Fixed error envelope: `{"error":{"code":CODE,"message":MESSAGE,"details":{}}}`.

| Status/code | Fixed message or existing authority |
|---|---|
| 400 `invalid_request`; 401 `authentication_required`/`invalid_token` | existing auth envelope/challenge unchanged |
| 403 `insufficient_ledger_role` | `Insufficient ledger permission.` |
| 404 `not_found` | `Not found.` |
| 409 `monthly_target_conflict` | `Monthly reference already exists.` |
| 409 `monthly_target_state_conflict` | `Stored monthly reference requires correction.` |
| 413 `request_body_too_large` | `Monthly reference request too large.` |
| 415 `unsupported_media_type` | `JSON content required.` |
| 422 `validation_error` | `Invalid monthly reference request.` |
| 503 `monthly_target_unavailable` | `Monthly reference operation unavailable.`; Retry-After: 1 |
| 500 `internal_error` | `Internal error.` |

Existing identity-provider/authorization availability codes remain unchanged.
Map only the named uniqueness violation to create conflict; unrelated integrity
defects are not duplicate success. Incompatible stored target state fails privately
with state conflict, not truncated/repaired data. All matched successes/errors,
including auth/denial, set `Cache-Control: no-store`. Cancellation/disconnect
control flow is not converted to 500; never log exception objects or payloads.

## 5. Transactions, concurrency and audit

Follow public payment-method/transaction resource patterns, not imports of their
private `_transaction`, `_target`, parsers or audit producers. Keep target rules,
HTTP coordination and IO in small cohesive target-owned modules. Each resource
operation owns a fresh clean inactive PostgreSQL/psycopg Session root and one
Connection, rejecting dirty/active/failed/autocommit contracts. GET uses READ
COMMITTED/READ ONLY for its single scoped query; mutations READ COMMITTED/READ
WRITE, UTC, local 5s lock/10s statement timeouts. Do not alter pooled defaults.

POST inserts, relying on DB uniqueness for concurrent creates; exactly one can
commit and the loser rolls back to fixed 409. PATCH and clear lock only the
scoped target FOR UPDATE; normal locks serialize mutations. No ledger-wide lock,
version column, ETag, idempotency key, outbox, event bus or generic repository.
PATCH applies supplied normalized fields to the locked latest row: omitted fields
are retained. Equal normalized values are a no-op: preserve updated_at/no audit.
Without optimistic versioning a later writer can overwrite the same fields;
this is explicit last-committed-write behavior, not lost-update detection.
Concurrent PATCH after clear gets 404; clear after PATCH clears the latest row;
repeated clear after absence gets 404 with no second event. Create after a
confirmed clear creates a new UUID. Never retry an uncertain operation for this.

For each actual create/update/clear, append exactly one AuditEvent atomically in
the same resource transaction: `monthly_target.created`, `monthly_target.updated`,
`monthly_target.cleared`,
resource_type `monthly_target`, server resource UUID, authorized ledger/acting
user and server-generated nonunique request correlation. Use the existing model
shape/SQL-NULL metadata (`none_as_null`), not the transaction module's private
producer. No amounts, notes, month, currency, previous/new values or body in audit.
Internal durable audit authority/resource IDs are this narrowly required business
record, not diagnostic logging/telemetry or a browser-storage exception; no new
public audit API or value history. Clear leaves its polymorphic audit reference
without adding a target FK or cascading away audit history.

Prepare detached validated response bytes inside the owner; return/construct
success only after acknowledged commit. Any validation, materialization, audit,
SQL or commit failure escapes the owner so rollback precedes HTTP mapping.
An audit failure must roll back the reference write too. Connection loss or lost
acknowledgement can mean committed data: fixed failure is not rollback proof.
Do not replay, compensate with deletion or adopt provisional IDs for cleanup.

## 6. Private frontend lifecycle and recovery

Add a target-owned strict Zod contract/API adapter, deterministic controller and
view/provider, not a write intent inside the report controller. Reuse
`useAuth().getSnapshot/request`, `useWorkspaceScope()` and its public stable
`getSnapshot/subscribe/reject` port. Future boundary inventory: backend
`models/monthly_target.py`, target contracts/service/HTTP and model/router
registration; frontend `features/targets/`, `/targets` page/layout, narrowly
necessary root provider/navigation/CSP/error-code allowlist callers. This is a
boundary description, not an implementation body or ordered task plan.

Place the one target provider under the existing root TransactionWorkspaceProvider
so a same-scope draft survives route changes; keep report provider behavior and
transaction draft/uncertain-save identity untouched. Construct inertly; connect,
subscribe, reconcile and disconnect after commit in layout effects with a neutral
SSR snapshot and StrictMode-safe cleanup. Do not start IO/subscriptions or read
SDK/storage in render. Own only one selection, one draft and bounded current
read/mutation attempt per tab; no history cache, SWR/background refresh, storage,
cross-tab broadcast of targets or new state framework.

Each attempt binds auth/workspace epoch, user, ledger, selected month/currency,
operation sequence and AbortController; item mutations also bind saved target ID
and submitted draft revision. Check current scope/role/navigation and ownership
before applying every success/error/denial and before any global scope rejection.
Abort is not sufficient: stale completions and stale denial must be ignored.
Use scope.reject only for a still-current collection/auth permission denial;
an item 404 alone may mean a concurrent clear, so read back that selection rather
than treating it as lost ledger membership. Reads use no-store and verify the
echo/target identity; all returned target payloads are strict boundary-validated.

Purge target results, draft, submitted snapshot and request ownership synchronously
on scope closure, auth verification loss/logout/account/ledger change, membership
loss or role change; abort pending IO before React/private observers publish.
Privacy takes precedence over keeping a draft; no automatic restoration/replay
after reauthentication. A current permission rejection closes private target
state through the existing scope port. Do not change how existing transaction
drafts recover. Check role metadata as well as epoch/user/ledger so same-ledger
role updates cannot preserve an editor draft under a viewer. No custom auth.

Dirty handling is explicit: selection drafts do not fetch until Apply. Changing
the applied month/currency with a dirty or uncertain target draft presents **Keep
editing**/**Discard target draft and change selection**; no silent overwrite or
autosave. A privacy scope change purges immediately without a confirmation that
could delay privacy, and the editor explains that boundary. In-app navigation
away retains the one same-scope target draft/submitted uncertainty in memory,
aborts reads and hides saved result data. Returning offers Resume/Discard, never
a write replay; no global router interceptor is needed. Pending mutation on
navigation becomes uncertain, aborts locally and ignores late completions.
Page close/reload warns for dirty/pending/uncertain work with beforeunload where
supported, but cannot guarantee prevention or persistence. Explicit discard and
tab closure lose local draft only; an already dispatched write may still commit.

While submitting, freeze the draft and latch Save/Clear against double activation.
A recognized definite 4xx rejection preserves the editable same-scope draft and
announces fixed guidance (privacy denials instead purge). Network/timeout/abort,
malformed success, unrecognized errors or 5xx after dispatch enter uncertain,
not saved/rolled-back. Freeze further mutation; offer explicit **Check saved
reference** (GET only), show the latest state separately from the preserved
submitted draft, and require review/reconfirmation before a new write. A duplicate
409 likewise offers readback instead of upsert. Absence/zero/equality on readback
does not prove which overlapping request committed; state that another tab may
have changed it. No automatic resend on reconnect, focus, remount or auth refresh.
A failed GET is unknown, not absence; retry is explicit and respects the existing
bounded Retry-After handling. No mutation retry timer.

Do not put target amounts, notes, months or IDs into navigation URLs/history,
browser storage, logs, telemetry, error details or retained captures. The static
`/targets` navigation has no parameters/hash. Only authenticated API path/query/
body/response carries the required selection/resource data; the private durable
audit ID exception is described above. No new target values in existing draft
links. Render notes escaped; no raw API/SQL/DOM/auth/env/error capture. Existing
session-storage exceptions do not permit target storage. No claim against a
compromised host/provider or universal DLP.

## 7. Future validation and success criteria — NOT RUN

Written spec/ADR review by a fresh reviewer and human approval preceded the
linked implementation plan. The human has now explicitly approved that plan;
execution begins with T1 preparation, with independent tests and runtime not yet run.
That plan assigns fresh independent unit and security
authors, then real RED/GREEN implementation and independent quality/security
review. Source work stays on Mac, runtime on authorized Dell with retained tools,
no installs. Monitor PAUSED; Mac runtime hold; human functional acceptance NOT
RUN. This design change executes no product, migration, test, lint or build.

Required evidence before eventual implementation completion:

- Fresh guarded PostgreSQL migration upgrade/downgrade/re-upgrade proves exact
  target schema, unique/FK/check behavior and unchanged eight-table predecessor
  inventory/data. No existing records rewritten; no migration-created targets.
  PostgreSQL actual tests cover Decimal boundaries/rounding rejection, zero,
  nullable/Unicode-code-point notes, first-day dates and catalog packaging. SQLite
  smoke does not prove PostgreSQL NUMERIC/locking/authorization.
- Real verifier/mock-JWKS/member fixtures prove owner/editor/viewer read, owner/
  editor writes, viewer 403, nonmember/missing equal private 404, foreign item IDs
  under own ledger for PATCH/clear, next-request revocation/role downgrade, SQL
  ledger predicates, and independently unchanged target/predecessor/audit rows
  after denial. Follow the [tenant-isolation author guide](../../testing/tenant-isolation.md),
  not dependency overrides or fabricated authorization.
- Bounded concurrent gates/observers prove duplicate create one winner, scoped
  row locks, PATCH/clear races/no-op behavior, audit atomic commit and complete
  rollback on domain/materialization/audit/commit failure. Lost-acknowledgement
  tests never adopt response/provisional IDs, replay writes or delete unowned
  rows. Use existing exact operation-key ownership/private test failure patterns.
- HTTP boundary tests cover malformed/duplicate/oversized requests, notes XSS,
  fixed errors/no-store and payload-free repr/log/full-trace/JUnit privacy.
  Audit has only required IDs/event/SQL NULL metadata, no value/history copy.
- Controller and rendered tests cover deferred success/error/denial after every
  scope/role/selection/navigation change, synchronous purge, StrictMode/SSR,
  dirty Apply/cancel/discard, retained navigation draft, double submit, zero vs
  absence vs unknown, uncertain create/edit/clear, explicit readback/reconfirm,
  no automatic retry and unchanged financial drafts/report behavior.
- Playwright covers desktop/mobile configured projects, keyboard labels/focus/
  announcements, confirmation cancellation, long notes, max exact amount and
  320/390/768/1000/1440px overflow. Verify nonce/CSP matcher and fresh rendering
  nonce, static navigation, no browser/history/storage/telemetry leakage or
  screenshots/video/traces. Synthetic fixtures only. Emulation/automation does
  not certify physical-device, screen-reader speech or live-provider acceptance.

Proposed later commands from repository root (not executed here):

```sh
uv run --frozen --no-sync --offline --package personal-expense-intelligence-backend pytest backend/tests -q -ra --tb=short
uv run --frozen --no-sync --offline --package personal-expense-intelligence-backend ruff check backend
uv run --frozen --no-sync --offline --package personal-expense-intelligence-backend ruff format --check backend
uv run --frozen --no-sync --offline --package personal-expense-intelligence-backend mypy --config-file backend/pyproject.toml backend/app backend/tests
pnpm --filter frontend test
pnpm --filter frontend lint
pnpm --filter frontend typecheck
pnpm --filter frontend test:e2e
```

Production build is `pnpm exec next build --webpack` from `frontend/`, using the
existing retained runtime. Dell invocation must pin its actual retained wrappers,
external venv and owned fresh PostgreSQL privately; do not copy old temporary
paths as live configuration or print credentials. Full backend must have no
required skips/exclusions and full browser both configured projects, with
captures off. Future test counts/evidence must name the actual tested revision;
none is supplied or inferred by this written design. Source/privacy/whitespace
review alone is not runtime validation. No later-ticket work, merge, deployment,
exposure, deletion or cleanup is authorized by these proposed checks.

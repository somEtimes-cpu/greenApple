# PEI-022 — Transaction Schema

Status: Design approved, including all seven §15 decisions and the two planning
requirements recorded below. Implementation is not authorized.
Date: 2026-10-06.
Accepted predecessor: `2fd1d522afdfedd1ef7e2334b11473c9e1c080f8`.

The inspected committed checkout is at `8cf1740217cf9d66c9c925e1d50c45f89cfcffc2`,
one commit after the supplied accepted baseline. Its delta concerns payment-input
privacy tests/support/evidence and last_four OpenAPI metadata; it changes no model,
migration, runtime last-four validator or transaction policy. Preserve that delta
without declaring it accepted or incorporating its review into this ticket. This
design uses the named accepted baseline. Before execution, either separately review
and obtain acceptance of the extra delta and explicitly adopt its SHA, or execute
from exact `2fd1d522afdfedd1ef7e2334b11473c9e1c080f8`. The implementation plan
defaults to the exact accepted baseline; the extra commit is not implicitly
accepted. No branch reset, merge or predecessor modification is authorized by this
design/planning work.

## 1. Scope and authority findings

PEI-022 adds the Transaction persistence model, value enums, structural constraints,
minimal indexes and an additive migration. A narrow Decimal binding check belongs
to the persistence contract (§4); no transaction operation service is introduced.
Acceptance proves persistence and invariants, not a usable transaction product API.

Read authority:
[AGENTS.md](../../../AGENTS.md), [CODEX_START_HERE.md](../../../CODEX_START_HERE.md),
[DESIGN.md](../../../DESIGN.md) §§11–12, 20–22, 32, 38, 55,
[V1_ENGINEERING_SPEC.md](../../../V1_ENGINEERING_SPEC.md) §§4–6.13, 6.15, 6.21,
15, 23, 37, [SECURITY.md](../../../SECURITY.md) §§3–6, 9, 15, 19–20, 25,
[DEPLOYMENT.md](../../../DEPLOYMENT.md) §10, and
[IMPLEMENTATION_PLAN.md](../../../IMPLEMENTATION_PLAN.md), PEI-022–025.

| Area | Already required | Recommendation / deliberate deferral |
|---|---|---|
| Ownership | V1 §6.13 and SECURITY require direct ledger_id. DESIGN §11.2 still has an earlier proposed user_id. | Resolve the discrepancy explicitly in an ADR: ledger ownership; created_by_user_id is provenance only. |
| Money | NUMERIC(19,4), Decimal, unsigned magnitude plus direction. V1 §6.13 says CHECK amount >= 0; AGENTS and DESIGN §32 say non-negative. | Preserve zero. Explain the conflict with informal “positive only” wording rather than silently imposing >0. |
| Direction | inflow, outflow. | Use these exact values; no signed amount or third direction. |
| Kind | purchase, income, refund, reimbursement, transfer, adjustment. | Constrain direction compatibility as proposed in §3; no new kinds. |
| Status | confirmed, voided; default confirmed. | Roadmap “void status” means voided. No literal void, draft, pending or deleted status. |
| Occurrence | occurred_on DATE required; occurred_at TIMESTAMPTZ optional in V1. Date is sufficient for receipts under DESIGN §55.3. | Keep both; date is the stable business date, timestamp optional additional precision. |
| Counterparty | Optional merchant_display_name/source_name VARCHAR(255), merchant_id FK in the eventual schema. | Keep the text now; defer merchant_id because merchants does not exist. No new payee entity/column. |
| Metadata | Nullable notes TEXT, nullable payment_method_id, required creator FK and row timestamps. | Retain these. No new financial fields, provider identifiers or raw evidence payload. |
| Proposal source | Eventual nullable created_from_proposal_id FK. | Defer with its absent table; no unconstrained UUID placeholder or proposal table now. |
| Categories | Allocations hold categorization; no canonical category_id on transactions. | Entire allocation model/service remains PEI-023. |
| Payment integrity | PEI-021 methods belong to a ledger and can become inactive. | Composite same-ledger FK now; selection eligibility later in PEI-024. |
| Operations | PEI-024 owns create/list/detail/edit/void; PEI-025 owns entry UI. | No transaction routes, DTO/API contract, repository/service CRUD or UI in PEI-022. |

The user introduces strict positivity as a question to settle, while the concrete
existing contract explicitly permits zero. Section 4 recommends retaining the
concrete non-negative rule, now approved in §15. No
financial semantics are inferred solely from the approximate prompt field names:
use `transaction_kind`, `occurred_on` and `voided` from the actual specification.

### Accepted foundation and actual schema

- PEI-010 supplies User/Ledger/LedgerMembership UUID/FK foundations:
  [design](2026-09-28-pei-010-user-ledger-membership-design.md) and
  [plan](../plans/2026-09-28-pei-010-user-ledger-membership.md).
- PEI-011 supplies verified ExternalIdentity:
  [design](2026-09-28-pei-011-external-jwt-verifier-design.md) and
  [implementation record](../plans/2026-09-29-pei-011-external-jwt-verifier.md).
- PEI-012 supplies atomic provisioning, timezone and base-currency policy:
  [design](2026-09-30-pei-012-me-provisioning-design.md),
  [plan](../plans/2026-09-30-pei-012-me-provisioning.md),
  [validation](../../validation/pei-012.md). PEI-020's accepted
  [ADR 0005](../../adr/0005-pei-020-customizable-defaults.md) controls subsequent
  category recovery; nothing here changes provisioning.
- PEI-013 supplies fresh LedgerAccess and request authorization, with a separate
  resource transaction and documented in-flight revocation limit:
  [design](2026-09-30-pei-013-ledger-authorization-design.md),
  [plan](../plans/2026-09-30-pei-013-ledger-authorization.md),
  [validation](../../validation/pei-013.md).
- PEI-014 supplies exact synthetic ownership and PostgreSQL test isolation:
  [design](2026-10-01-pei-014-cross-tenant-authorization-test-harness-design.md),
  [plan](../plans/2026-10-01-pei-014-cross-tenant-authorization-test-harness.md),
  [guide](../../testing/tenant-isolation.md), [validation](../../validation/pei-014.md).
- PEI-015's [design](2026-10-02-pei-015-frontend-login-session-design.md),
  [plan](../plans/2026-10-02-pei-015-frontend-login-session.md) and
  [validation](../../validation/pei-015.md) establish browser session and `/me`
  boundaries only; no frontend work follows from adding a table.
- PEI-020's [design](2026-10-04-pei-020-category-schema-api-design.md),
  [plan](../plans/2026-10-04-pei-020-category-schema-api.md),
  [guide](../../testing/categories.md) and [validation](../../validation/pei-020.md)
  establish scoped resource operations and structural test-failure privacy.
- PEI-021's [design](2026-10-05-pei-021-payment-method-schema-api-design.md),
  [plan](../plans/2026-10-05-pei-021-payment-method-schema-api.md),
  [ADR 0006](../../adr/0006-pei-021-ledger-payment-methods.md),
  [guide](../../testing/payment-methods.md), [validation](../../validation/pei-021.md),
  [model](../../../backend/app/models/payment_method.py) and
  [migration](../../../backend/alembic/versions/20261005_0003_payment_methods.py)
  establish optional singleton Cash and nonunique card metadata.

Actual registered tables are users, ledgers, ledger_memberships, categories and
payment_methods. Head revision is **20261005_0003**. There is no Transaction,
TransactionAllocation, Merchant, TransactionProposal or TransactionRelation table,
no money persistence type, and no transaction route to extend.

PaymentMethod has a global UUID primary key, ledger_id FK, cash/card checks,
nullable descriptive fields, required card last_four, active and UTC timestamps.
Its indexes are ix_payment_methods_ledger_id and the partial unique
ux_payment_methods_ledger_cash. There is **no composite unique key on (ledger_id,
id)** yet. Adding that key for transaction referential integrity is an explicit
PEI-021 schema extension, not an existing capability.

## 2. Proposed Transaction schema

Table name: `transactions`. UUIDs are generated server-side/application-side using
the established UUID4 convention; no external transaction IDs or user-owned parallel
table. All fields below are present in V1 §6.13; staged omissions follow the table.

| Column | Persistence contract | Meaning |
|---|---|---|
| id | UUID primary key, generated UUID4 | Stable transaction identity. |
| ledger_id | UUID NOT NULL FK ledgers.id | Direct ownership; no default, no cascade. |
| direction | VARCHAR(16) NOT NULL, constrained values | inflow or outflow; no default. |
| transaction_kind | VARCHAR(24) NOT NULL, constrained values | The six specified kinds; no default/inference. |
| amount | NUMERIC(19,4) NOT NULL, Decimal mapping, bounded non-negative CHECK | Magnitude; no default or binary float. |
| currency | CHAR(3) NOT NULL, three ASCII uppercase letters | Recorded currency; explicit, no automatic USD/base-currency substitution. |
| occurred_on | DATE NOT NULL | Authoritative business calendar date; no current-date default. |
| occurred_at | TIMESTAMPTZ NULL | Optional precise occurrence instant; no invented midnight. |
| merchant_display_name | VARCHAR(255) NULL | User-visible merchant/counterparty description, not global merchant identity. |
| source_name | VARCHAR(255) NULL | Optional source/payer description, useful for income/refund/reimbursement. |
| payment_method_id | UUID NULL, composite FK with ledger_id | Optional reference to a method in the same ledger. |
| notes | TEXT NULL | Optional user commentary; no extraction/proposal blob. |
| status | VARCHAR(16) NOT NULL DEFAULT 'confirmed' | confirmed or voided. |
| created_by_user_id | UUID NOT NULL FK users.id | Creator provenance; never tenant ownership/permission. |
| created_at | TIMESTAMPTZ NOT NULL DEFAULT now() | Row creation time. |
| updated_at | TIMESTAMPTZ NOT NULL DEFAULT now() | Last explicit application change time. |

Nullable text must be nonblank when present: portable CHECKs on
length(trim(value)) > 0; explicit length <=255 for the two bounded descriptors
also preserve SQLite smoke behavior. Notes retain the spec's TEXT shape with no
new schema length cap; PEI-024 must set its bounded request/notes validation
policy. The DB trim check covers ordinary spaces, not every Unicode whitespace
or control character. No claim of complete text sanitation is made by these checks.
Do not silently trim or recategorize stored values in this migration.

Both merchant_display_name and source_name may be null or present. Do not invent
an exclusivity/kind-required rule: a refund can identify a merchant and a payer,
and unknown counterparty text is valid. No separate payee column, global merchant
creation or duplicate merchant table. Notes may contain meaningful multiline text.
Payment descriptor digit rules do not automatically apply to transaction notes
or merchant descriptions; their data purposes differ, and those finite defenses
are not universal DLP.

**Explicit staged omissions:** merchant_id and created_from_proposal_id from the
full V1 schema await the actual Merchant and TransactionProposal tables. Add those
nullable FKs in their owning future tickets; PEI-052/056 cover proposal persistence
and acceptance. Do not create placeholder tables, unvalidated UUID columns or use
notes for provenance. Record this approved sequencing clarification in an ADR because
V1 §6 lists the eventual conceptual schema. created_by_user_id can be implemented
now because users already exists.

No category_id, allocation total/count, transfer_id/paired_transaction_id,
reimbursement_group_id, evidence link, account balance, exchange rate, receipt JSON,
is_deleted, void_reason, version or deduplication hash is added.

## 3. Enums and direction/kind compatibility

Expose small Python string enums: TransactionDirection, TransactionKind and
TransactionStatus. Persist their lowercase **values**, not Python member names.
Use non-native constrained strings with named PostgreSQL CHECKs; do not create
PostgreSQL enum types. SQLAlchemy's enum/string mapping must retain exact declared
lengths and migration parity. Direct SQL must still face the same allowed-value
checks; Python typing alone is not an integrity boundary.

| transaction_kind | inflow | outflow | Interpretation |
|---|---|---|---|
| purchase | reject | allow | A recorded purchase/expense paid by the user. |
| income | allow | reject | Money earned/received as income. |
| refund | allow | reject | Seller returns some/all of a previous purchase's money. |
| reimbursement | allow | reject | Another party repays a cost initially borne by the user. |
| transfer | allow | allow | A directional observation of movement between the user's own financial locations. |
| adjustment | allow | allow | An explicitly classified increase/decrease correction; not an automatic fallback for bad input. |

This matrix is a recommendation derived from the product semantics, not a matrix
already written in the spec. Add a row-local CHECK for it **now**, in addition to
allowed-value and NOT NULL checks. It is small, stable and does not require absent
relation/allocation tables. Later service validation must repeat it for useful
safe errors, while PostgreSQL protects every writer. Never silently change kind,
direction or amount sign to force a row through the matrix.

For both statuses, exactly these eight kind/direction pairs remain valid. Voiding
an invalid pair must not bypass the constraint. Future expense repayments made
by the user are not automatically `reimbursement/outflow`; the current concept is
incoming repayment. Refund reversals, repayment corrections or new concepts must
be designed in their future relation/workflow ticket, not forced into negative
amounts or broadened enum meaning here.

Refund and reimbursement remain distinct even without links. PEI-022 does not
prove there is an original purchase, cap a partial refund against it, attach a
claim, compute reimbursed totals or shift an economic period. Those cross-record
semantics remain with PEI-070 relations and reimbursement tickets. A standalone
inflow can carry its known kind before those optional links exist.

## 4. Money representation and limits

**Recommendation: permit zero, reject negative amounts.** This preserves explicit
V1 §6.13 `amount >= 0`, its Decimal `ge=0` models, DESIGN §32 and AGENTS. DESIGN
§55.1 and the prompt's “positive” phrasing are ambiguous against those rules;
record the non-negative interpretation in the approval/ADR. Choosing strict >0
instead would change the existing contract and require an explicit amendment.

The inclusive domain is **0.0000 through 999999999999999.9999**: 15 integer digits,
four fractional digits. The smallest positive quantum is 0.0001. Zero represents
a known zero-value record, not missing/unknown money; amount is never null or
silently defaulted. Zero is allowed under every legal pair/status. A direction is
still required, and neither signed negative zero nor negative amounts encode flow.

For ordinary financial interpretation, outflow decreases and inflow increases;
store the magnitude unchanged. No generated signed_amount column or calculation
service is added. Transfer and void exclusions are separate semantic predicates,
not alterations of amount. No FX conversion or currency-specific two-decimal
rounding; V1 storage precision remains four decimal places for every currency.

### Database guarantee versus original-input guarantee

PostgreSQL NUMERIC with declared scale rounds excess fractional places before
storage. `NaN` also has special comparison behavior, so >=0 alone is insufficient.
Use a finite lower/upper-bound CHECK on the stored value, in addition to
NUMERIC(19,4) and NOT NULL; the upper finite bound rejects NaN. This CHECK cannot
recover an original value already rounded or converted by a caller. These type
behaviors are documented in [PostgreSQL numeric types](https://www.postgresql.org/docs/17/datatype-numeric.html).

Recommend a **small transaction amount binding type** backed by
Numeric(19,4, asdecimal=True), not a general money framework or transaction service:

- Accept Decimal only on the supported ORM/Core typed-column write path; reject
  float, bool, int and string rather than coercing them. Callers construct Decimal
  from known decimal text. Reject non-finite values, out-of-range and negative values.
- Require exact representability at four places. Decimal('1.23000') is legal
  because discarding trailing zeros changes no value; nonzero excess precision is
  rejected, never rounded. Normalize accepted zero to unsigned Decimal zero.
- Perform exact validation/canonicalization without ambient Decimal precision or
  rounding-mode dependence; any local context must accommodate the full 19 digits.
  Do not call float at any step. PostgreSQL/psycopg round trips must return Decimal.
- Errors use a fixed payload-free message. SQLAlchemy may wrap them with statement
  parameters, so tests must handle that failure structurally before reporting (§12).

SQLAlchemy supports augmenting bind validation while preserving the underlying
SQL type through [TypeDecorator](https://docs.sqlalchemy.org/en/20/core/custom_types.html).
This guard is justified here by the explicit Decimal-money acceptance requirement:
Numeric(asdecimal=True) alone does not reject incoming Python floats. Its compiled
schema remains NUMERIC(19,4), not a custom database domain or trigger.

Raw SQL/casts or SQL expressions bypassing typed binds remain trusted-writer
escape hatches: PostgreSQL can store a valid rounded magnitude without knowing
whether a float or excess-scale input produced it. Do not claim the DB proves an
input's Python type or that a scale(value) CHECK can detect discarded digits.
Future HTTP validation must reject ambiguous money inputs before typed persistence;
that DTO/parser belongs to PEI-024. SQLite numeric behavior is smoke only and
cannot establish exact monetary round-trip fidelity.

## 5. Currency and occurrence dates

### Currency

Keep CHAR(3) with a portable CHECK that the **stored value** contains exactly three
ASCII uppercase letters. Stored lowercase/Unicode lookalikes, blanks, short codes
and numeric codes fail. This is not proof of the original caller input: PostgreSQL
pads short CHAR inputs, can discard excess trailing spaces, and explicit CHAR(3)
casts can truncate a longer value before the CHECK runs. Thus an original `USD `
or explicitly cast `USDX` can produce an accepted stored `USD`. Test these behaviors
explicitly; do not describe them as exact wire-input rejection. The semantic domain
is ISO 4217 codes, as specified. The DB shape check does **not** certify catalog
membership; do not equate “three letters” with a recognized code.

No currency table, remote lookup, FX machinery or frozen catalog is added. Consistent
with PEI-012's deferral, PEI-024 must define exact wire-input validation and catalog
membership at its input boundary before exposing transaction creation. Unknown
currency must not silently become USD. The recorded currency need not equal
Ledger.base_currency; no constraint or
conversion enforces equality. PaymentMethod has no currency relationship to enforce.

### Occurrence versus row timestamps

occurred_on is the required date used for date filtering and later economic-period
reporting. occurred_at, when known, is an additional timezone-aware instant stored
using TIMESTAMPTZ and read in UTC. Date-only evidence leaves it null; do not invent
a time, assume midnight UTC, or substitute created_at for occurrence.

Recommend treating occurred_on as the explicitly recorded business calendar date,
independent of the UTC calendar date of occurred_at. The optional timestamp does
not rewrite the date. Travel/source-local dates can differ from the ledger's current
local calendar date. A later capture service may use ledger timezone when deriving
a date from a timestamp, but must persist that result once and must not recompute
history when timezone settings change. No per-row timezone/original-source-text
column is added; extraction provenance remains later evidence work.

No CHECK of `occurred_on = occurred_at::date`: that would depend on session timezone
and reject legitimate near-midnight/source-local records. Nor should a CHECK query
Ledger.timezone. Calendar consistency/derivation from source evidence is a future
input rule, not invented database inference here. The future input boundary must
reject naive timestamps or require an explicit interpretation; TIMESTAMPTZ itself
does not certify that the input included an offset. PostgreSQL stores the instant,
not the original time-zone label. [PostgreSQL date/time types](https://www.postgresql.org/docs/17/datatype-datetime.html).

Use Python date for occurred_on and aware datetime for known occurrence/audit times.
No arbitrary “must be before today” check or created_at/occurred_at ordering rule:
backdated entry is normal. Native DATE/TIMESTAMPTZ types do not constitute a full
Python-representable-date or source-quality validator; PEI-024 must reject unsupported
special/out-of-range date inputs. There is no date-parsing API in PEI-022.

created_at/updated_at default to now() on insertion, under the accepted UTC session
convention. No automatic update trigger is added. As with predecessors, later
services must explicitly set updated_at=statement_timestamp() for real edits,
including a status transition, and preserve created_at. A direct SQL update that
omits updated_at is not magically audited; tests must not claim such a guarantee.

## 6. Transfer representation

A transfer row is one directional observation of movement between the user's own
financial locations. It has the same non-negative magnitude convention,
explicit currency, occurrence and status as other rows. Outflow records the
leaving side; inflow records the arriving side. Neither side is income or spending
merely because direction says inflow or outflow.

PEI-022 records **classification**, not double-entry balancing. It does not assert
that a matching opposite row exists, auto-create a second leg, ensure paired sums,
resolve destinations, infer transfer from Cash/card metadata or prove ownership of
a described account. Payment methods are optional descriptive references, not a
new account/location model. A transfer with no payment method is valid.

Two future rows may represent two sides; a future relation layer can pair them
when evidence/workflow justifies it. Do not add a transfer linkage column, self-FK,
unique pairing key or constraint forcing two rows now. Pairing, cross-currency
conversion, cross-ledger permissions and partial/fee treatment require their own
design. No speculative transfer UI or relation implementation is necessary to
make `transfer` a first-class enum value.

Future spending/income and adjusted-spending totals must explicitly exclude
transfer rows, including an unpaired single leg. Do not depend on opposite legs
cancelling: even a net-zero pair inflates naive gross inflow/outflow totals. A
future report that intentionally shows location movements must label that view
and decide its transfer presentation explicitly; this ticket builds no report and
does not redefine the spec's separate cash-flow/personal-spending concepts.
The schema makes correct filtering possible; it cannot make arbitrary future
aggregate SQL financially correct by itself.

## 7. Status and void semantics

`confirmed` is the default stored financial fact. `voided` marks a retained fact
that no longer contributes to financial totals. It is not a deletion, refund,
reversal, negative transaction or proposal state. There is no persisted draft or
pending Transaction; later TransactionProposal remains a separate model.

A void operation, when implemented in PEI-024, changes status and updated_at only.
It preserves UUID, ledger, amount, currency, direction, kind, occurrence, text,
payment reference, creator and created_at. It must not zero the amount, invert
direction, change kind to adjustment or null historical relationships. Repeated
void should preserve state/timestamps when nothing changes, following existing
no-op conventions. No void operation service/endpoint is added in PEI-022.

All enum, money, direction/kind and FK constraints still apply to voided rows.
Future normal financial totals exclude them regardless of kind; historical/audit
views may display them explicitly. No report/filter is implemented now.

A row-local CHECK cannot prove that a status update preserved old fields or only
moved confirmed→voided. This design adds no trigger, transition journal or immutable
row-history mechanism. The DB can represent a change back to confirmed; that is
**not authorization to expose restoration**. No restoration API is designed here;
any future restore must be explicitly approved with timestamp/audit semantics.
Likewise, arbitrary privileged SQL can edit or delete a row. Persistence supports
the intended void policy; application transition enforcement and durable audit
behavior remain PEI-024/future audit work, not purported PEI-022 guarantees.

## 8. Same-ledger PaymentMethod integrity

### Alternatives

| Strategy | Assessment |
|---|---|
| Global FK payment_method_id→payment_methods.id plus later service checks | Minimal DDL, but permits an invalid cross-ledger relationship from any missed check/direct writer. Deferring the invariant offers no schema benefit once both tables exist. |
| Composite FK backed by composite uniqueness | **Recommended.** Enforces the relationship for INSERT/UPDATE and concurrent parent changes without application check-then-insert correctness assumptions. |
| Trigger, duplicate ownership data or RLS | Unnecessary for a two-column relational invariant; expands policy/maintenance scope. |

Add a nonpartial unique index **ux_payment_methods_ledger_id_id** on
payment_methods(ledger_id, id). The global id PK already makes these pairs unique,
but the explicit pair is needed as an FK target. Retain existing PK, ledger lookup
index, Cash partial index and every metadata constraint unchanged; do not combine
this with index cleanup or new card uniqueness.

Declare a single composite FK:

```text
transactions(ledger_id, payment_method_id)
    → payment_methods(ledger_id, id)
```

Keep the independent transactions.ledger_id→ledgers.id FK. Use default MATCH SIMPLE,
immediate/non-deferrable checking and NO ACTION on delete/update; no cascade or
SET NULL. payment_method_id may be null while ledger_id is always required. No
redundant standalone payment-method FK is necessary. Nonpartial unique indexes
are valid PostgreSQL FK targets, and MATCH SIMPLE allows an optional component;
see [PostgreSQL constraints](https://www.postgresql.org/docs/17/ddl-constraints.html).

Consequences:

- Null method is valid; a nonexistent ledger remains invalid under the direct FK.
- A non-null method must exist in exactly the same ledger. A global matching UUID
  in another ledger is insufficient. Both INSERT and UPDATE are protected.
- Changing a referenced method's ID/ledger or deleting it cannot leave a dangling
  relationship; it is rejected while references remain. Deleting a ledger/user
  must not cascade-delete history through these FKs.
- active is **not part of the key or FK condition**. Payment deactivation leaves
  all transaction rows intact, including voided history. A transaction may retain
  or structurally reference an inactive method; schema does not classify new versus
  historical selection.

Recommend that PEI-024 reject a newly selected inactive method for create/change
while allowing unchanged historical references. Its authorization/selection race
and error mapping must be designed there; no active-method check, trigger or method
reactivation is introduced here. Absence of a method remains valid; no Cash fallback
is provisioned. Cash stays PEI-021's optional singleton, including inactive rows.

This FK is relational integrity, not request authorization. It does not establish
that the caller is a member, nor prevent an unauthorized caller with arbitrary SQL
access from writing a self-consistent row. PEI-024 must still use fresh LedgerAccess,
scoped reads/writes and non-revealing errors before surfacing any constraint failure.

## 9. Creator provenance and future tenant boundary

created_by_user_id references an existing User with NO ACTION deletion/update;
there is no direct ownership shortcut. Future create operations derive it from
LedgerAccess.user_id, never body/JWT profile metadata. Preserve it through later
edits and voiding. Do not link it to the mutable LedgerMembership pair: membership
revocation must not make existing transaction history invalid or block revocation.

The database checks creator existence, not whether that user had membership at
creation time. The latter is a request/service assertion. No second user-scoped
transaction view/model or user filter replaces ledger scope. Deleting a referenced
User may require a future explicit retention/anonymization decision; this ticket
adds neither user deletion nor automatic provenance removal.

Future PEI-024 follows verified identity→fresh LedgerAccess→minimum role→SQL with
Transaction.ledger_id==access.ledger_id, plus Transaction.id for item operations.
The mandatory resource isolation tests still belong to that future API. A composite
payment FK and PEI-014 fixtures do not prove list/detail/write/void authorization
for endpoints that do not yet exist.

## 10. Constraints, indexes and limits of enforcement

Implement these named structural invariants in both model metadata and migration:

- Required fields/PK, direct ledger FK and creator FK.
- Exact direction, transaction_kind and status CHECKs, plus the §3 compatibility
  CHECK for both statuses.
- Finite inclusive amount bounds with NUMERIC(19,4), no nullable money.
- Currency ASCII-uppercase three-character CHECK; no lookup into another table.
- Nullable text nonblank checks and descriptor length checks as specified in §2.
- Composite same-ledger payment FK and prerequisite parent unique index.
- Native DATE and timezone-aware timestamp column declarations/defaults.

Use database constraints for stable row/relationship invariants, typed amount bind
validation for original Python-value fidelity, and later services for input/permission/
transition policies. Do not add application-only topology checks where the composite
FK suffices, or claim native types enforce full product policy.

Minimal additional transaction indexes:

| Index | Concrete purpose |
|---|---|
| transactions primary key (id) | Stable identity and item lookup with an additional ledger predicate. |
| ix_transactions_ledger_occurred_on_id on (ledger_id, occurred_on DESC, id DESC) | The roadmap's ledger-scoped dated history and date-range access; UUID tie-breaker without inventing precise time for date-only records. |
| ix_transactions_ledger_payment_method on (ledger_id, payment_method_id) | Scoped method filtering explicitly listed in V1 §15, and referencing-side FK lookups. |

No extra standalone ledger index; the date index has that leading column. No
standalone status/kind/direction index: low-cardinality global indexes do not follow
a concrete ledger query. Status/kind predicates can initially filter within the
ledger/date range. No partial confirmed-only index until the actual normal/history
query workload is designed; voided history remains indexed. No amount/text-search/
creator/occurred_at index, partitioning or denormalized totals. Revisit from real
PEI-024/report queries and measurements; do not claim tiny-fixture planner choices
prove performance. The separate parent pair index is specifically for integrity.

## 11. Additive migration and predecessor compatibility

Proposed new revision **20261006_0004**, exact down_revision **20261005_0003**.
Scope is the parent unique index, empty transactions table and its owned indexes/
constraints. Add the Transaction model to existing metadata registration. No
schema bootstrap framework, money library dependency or predecessor rewrite.

On an existing PEI-021 database, the pair index is valid because id is already a
primary key. Duplicate card descriptors/last_four remain legal. No predecessor
row is changed, merged, deactivated or reseeded. No transactions are backfilled;
new and established ledgers both have zero rows until future authorized writes.
`/me`, Cash policy, category defaults and frontend responses remain unchanged.

Use an ordinary transactional PostgreSQL migration, not a concurrent-index/multi-
phase rollout scheme. Creating the small metadata index acquires normal DDL locks;
run the migration once before application rollout as DEPLOYMENT §10 specifies.
No zero-downtime claim. Failure rolls back the new objects on PostgreSQL; don't
commit a partially installed FK/key pair. No data repair or disabling FK checks.

Downgrade 20261006_0004→20261005_0003 drops transactions (including its owned PK,
FKs, CHECKs/indexes), then drops **only** ux_payment_methods_ledger_id_id. It must
preserve payment_methods and all its preexisting indexes/checks/rows, categories,
users, ledgers and memberships. No CASCADE broadening and no drop of PEI-021's
payment table. Transaction data is destroyed by this downgrade: it is disposable-
test tooling, not a recommended operational rollback after financial records exist.
Prefer a forward correction or reviewed restore procedure for populated deployments.
Future dependent migrations must be removed in dependency order, not bypassed.

Use portable explicit CHECKs and a nonpartial unique index so SQLite migration/
metadata smoke does not require rebuilding PaymentMethod or custom SQL functions.
Enable SQLite FK enforcement in FK smoke tests; its default-disabled behavior is
not evidence of referential integrity. PostgreSQL remains authoritative for money,
TIMESTAMPTZ behavior, FK races, actual DDL and acceptance. Update exact head/table
expectations without weakening any test-target/empty-schema/ownership guard.
Preserve predecessor migration tests against their named revisions: a PEI-021
inventory captured at 20261005_0003 must not be compared with the new moving head
after re-upgrade. Keep that historical revision proof and current-head parity
separate, rather than excluding the new index/table from global parity checks.

## 12. Privacy and trustworthy schema tests

Use synthetic data only. Normal diagnostics/evidence must not disclose merchant/
source text, notes, amounts, currency-linked financial facts, payment metadata,
transaction/ledger/user UUIDs, raw rows/snapshots, SQL parameters or database URLs.
Enums, SQLSTATEs, constraint names, migration revisions and fixed outcome/counts
are sufficient for test evidence. No transaction audit-event table/outbox or new
production logging is needed for a schema-only ticket; future mutation auditing
is not permanently waived.

Carry forward accepted PEI-020/021 structural failure hygiene:

- Exact complete snapshots have redacted repr, including all newly sensitive
  columns. Do not weaken equality or omit money/text to make assertions private.
- Expected SQLAlchemy/driver/bind errors may retain statements and params. Inspect
  them inside a protected work frame; return fixed classifications, never the
  exception object or payload-bearing traceback. A sanitized message alone is
  insufficient.
- Let a dedicated private-failure signal unwind the real test work and cleanup
  before a fresh fixed assertion outside the exception handler. Test actual model/
  SQL/migration caller frames, not just a helper called with artificial arguments.
- Parametrize safe **case names**, constructing amounts/IDs/text/rejected payloads
  inside that protected frame. Safe pytest IDs on raw parameter values do not
  prevent locals/callspec disclosure. Also inspect passing JUnit test names.
- Child controls scan stdout, stderr, full rendered long/full tracebacks and JUnit
  with untruncated locals/arguments. Include amount representations, text/notes,
  transaction and parent UUID canonical/hex forms and payment metadata. Scan short
  numeric metadata as scalars, avoiding unrelated address/timing substrings.
- Capture/scanner frames finish before a parent assertion can render their locals.
  Clear both pytest logging buffers if a disclosure is detected; never forward
  raw child output. Owner-only temporary sentinels/reports are deleted in finally.

The later inspected privacy correction makes this last callspec failure mode
concrete, but PEI-022 does not modify/re-review it. New schema tests must meet the
privacy requirement regardless of which later correction is in an execution branch.
This is tested artifact hygiene, not protection against arbitrary host/debug dumps
or administrators with direct database access.

## 13. Schema acceptance and sensitivity

Acceptance must run on actual guarded disposable PostgreSQL with zero required
skips/xfails, plus migration/model smoke, Ruff and strict type checks. No transaction
API fixture, auth override or production probe is introduced. The following are
design acceptance obligations, not an implementation task list or executed evidence.

### Money, enums and occurrence

- Mapped ORM and typed Core writes/readbacks preserve Decimal exactly, including
  zero, minimum positive quantum, ordinary fractional values and maximum magnitude.
  Test under changed ambient decimal precision/rounding; no float conversion.
- Reject float/bool/int/string binds, non-finite Decimal, negative, too large and
  nonzero excess fractional precision before SQL; permit redundant trailing zeros.
  Inspect fixed errors privately. Direct parameterized SQL separately proves DB
  nonnegative/upper/NaN/null behavior, with no false original-input guarantee.
- Characterize raw NUMERIC over-scale rounding in a rollback-only test so a future
  author cannot mistake the column for strict input validation. Do not rely on that
  rounding for supported writes or construct financial expected values from floats.
- Test all 24 direction×kind×status combinations: 16 legal, 8 illegal under §3,
  plus each unknown/case-mismatched/null enum. Transfer accepts both directions for
  confirmed and voided. Defaults produce confirmed; literal void is rejected.
- Date-only rows round-trip occurred_on with null occurred_at. A known aware instant
  returns UTC without changing its separate business date. Include a near-midnight
  non-UTC input and an economic date different from creation time. Prove no timestamp
  is synthesized. Currency CHECK tests reject invalid stored forms and do not
  require the ledger's base currency. Separately characterize CHAR padding,
  excess-space coercion, uncast non-space overlength failure and explicit truncating
  casts. An accepted coerced value proves only stored integrity; these tests are
  neither exact original-input validation nor ISO-catalog evidence.
- A status-only update plus explicit updated_at preserves every other stored value
  and creator/reference; voided rows still satisfy the full matrix and money rules.
  This demonstrates schema support, not a nonexistent void service or audit log.

### Relationship and historical integrity

- Nonexistent ledger/creator fail; null payment succeeds only with an existing
  ledger. A/A and B/B method references insert successfully with matching metadata.
- A transaction in Ledger A referencing B's Cash, active card or inactive card
  fails the composite FK; reverse the actors/ledgers too. Repeat on UPDATE of
  method ID and ledger_id, including voided transactions. State is unchanged after
  each rejected statement/transaction.
- Referenced parent deletion or parent key/ledger change fails without cascade;
  removal of creator membership succeeds without losing history. The creator FK
  alone must not be misreported as membership enforcement.
- Create a transaction with a same-ledger active method, then deactivate through
  the **existing real payment API** with a real verified token/membership. It remains
  204 and the transaction's complete row/reference survives. Cash and card both
  work; repeat/reactivate preserves identity. This exercises predecessor API
  compatibility, not a new transaction endpoint.
- Direct schema insertion referencing inactive same-ledger metadata remains valid.
  No method is auto-created/reactivated and an empty ledger's optional Cash state
  remains valid. PEI-024 later owns rejecting a newly selected inactive method.
- Verify FK concurrency with a bounded parent-change/delete gate and PostgreSQL
  blocking observation: a child insert and parent delete/rekey must never both
  commit a dangling/cross-ledger relationship. Explicit commits, independent
  observers and finally release/join; no arbitrary sleeps or application-only
  existence lookup used as the proof.

### Migration, ownership and actual scope

On a separately owned test database, apply exact predecessor 20261005_0003 and
commit synthetic users/ledgers/memberships/categories/payment methods, including
inactive Cash and identical cards. Upgrade: exact predecessor rows are unchanged,
transactions is empty, schema delta is limited to approved objects, and model/
migration parity passes. Add synthetic transaction rows; downgrade to predecessor:
transaction-owned objects and the added pair index disappear, all predecessor
rows and complete relation/index/constraint/column/default inventory match before.
Re-upgrade gives the same new schema and zero transactions. Do not downgrade a
shared session fixture's database behind another test's back.

Function-scoped scenarios track only exact created transaction UUIDs. Rollback-only
constraint cases create no cleanup ownership. Committed cases delete their own
transaction rows before payment-method rows, then existing category/membership/
ledger/user cleanup. Never use reachability, global truncation or data matching as
ownership. Unowned references fail cleanup and roll back rather than broaden it.
Schema tests need no HTTP201 creation-receipt mechanism for transactions, since
there is no transaction POST. Reuse exact committed direct-setup ownership only.

Assert production route/OpenAPI inventory remains unchanged: no transaction path,
allocation endpoint, test probe or UI. No allocations/proposals/merchants/relations/
claims tables appear. Existing auth/provisioning/category/payment tests remain
mandatory regression coverage; schema acceptance alone proves no future API's
isolation. PostgreSQL failure diagnostics must stay private even when assertions
or migration snapshots intentionally fail.

### Sensitivity controls

Disposable controls must make the intended regression fail, then restore exact
source/schema and rerun unmodified checks:

- Remove the compatibility CHECK → the invalid-pair DB test fails.
- Remove the amount upper bound → direct NaN rejection test fails; remove the typed
  amount guard → float/excess-scale rejection tests fail. A surviving lower-layer
  failure must not be misreported as the intended original-input rejection.
- Replace the composite FK with a global method-ID FK → real cross-ledger INSERT/
  UPDATE tests expose the invalid relationship, despite both UUIDs existing.
- Mutate an observed retained row immediately before the actual migration/history
  preservation assertion → exact equality fails without leaking money/text/IDs.
  Remove its real outer privacy boundary or restore raw test parameters → artifact
  controls must detect disclosure, including full traceback and JUnit names.

No retained weak-mode flags, copied alternate implementation or test-only production
routes. A missing fixture/DB/import error is not sensitivity evidence. Temporary
reports and SQL mutations stay within exact owned databases/processes and finally
cleanup. Committed evidence records only safe commands, counts, constraint/outcome
summaries and actual limitations; this design does not claim these tests ran.

## 14. Deferred obligations and documentation

Record the approved choices in a narrow transaction-schema ADR during later
implementation: ownership clarification, zero policy, direction matrix, staged
future FKs and the explicit PaymentMethod pair-index extension. Add a short schema
guide explaining Decimal binding versus stored-value checks, date semantics,
void/transfer interpretation and mandatory future authorization/selection rules.
Do not rewrite predecessor evidence or implement any of the obligations below.

| Ticket/scope | Remains outside PEI-022 |
|---|---|
| PEI-023 | Allocation table, category references, exact allocation sums, allocation service and its tenant integrity. Transaction rows may be stored without allocations in this schema milestone; this is not permission for PEI-024 saves to omit required balancing. |
| PEI-024 | Request/response DTOs, create/list/detail/edit/void operations, current LedgerAccess, same-ledger active-method selection, currency/date validation, transition enforcement, atomic allocations, pagination/error mapping and resource-specific isolation. |
| PEI-025/026 | Manual entry, picker, transaction detail/history UI and frontend state. |
| Evidence/proposals/merchants | Receipt extraction, merchant normalization, missing-table FK additions, TransactionProposal and acceptance provenance. |
| Refund/reimbursement relations | Original-transaction/claim linking, partial limits, groups, matching and adjusted-period accounting. |
| Transfer workflow | Pairing/relations, location/account models, balancing, fees, FX and UI. |
| Reports/other future work | Income/spending aggregates, transfer/void filters in actual reports, recurring transactions, imports, reconciliation and exports. |

No durable audit table, trigger framework, RLS, generic repository, infrastructure
service or financial posting engine is required to establish this table.

## 15. Approval record

The exact two directions, six kind names, confirmed/voided enum values,
NUMERIC(19,4), UUID ledger ownership and PEI-023/024/025 sequencing are already
explicit authority. The user approved all seven clarifications/recommendations below:

1. **Column staging and ownership:** use the sixteen-column schema in §2, including
   creator provenance and authorized text/notes; resolve DESIGN's proposed user_id
   to ledger_id. Defer merchant_id and created_from_proposal_id until their tables
   exist, without placeholders. Nullable text is nonblank if supplied; descriptors
   retain 255-character bounds and notes retains TEXT without a new schema cap.
2. **Direction/kind matrix:** purchase only outflow; income/refund/reimbursement
   only inflow; transfer/adjustment either direction, under either status. Enforce
   with DB CHECKs now and future service validation. No automatic reclassification.
3. **Zero and precision boundary:** preserve non-negative, including zero, despite
   informal positive-only wording. Approve finite bounds and the narrow Decimal-
   only, exact-scale binding guard; no silent rounding or float coercion in supported
   writes. Keep raw-SQL/NUMERIC and SQLite limitations explicit.
4. **Currency/date semantics:** explicit uppercase ASCII currency shape for the
   stored DB value, with CHAR padding/coercion limitations tested; exact original
   wire-input and catalog validation deferred to PEI-024; no base-currency equality
   or automatic conversion. Required business occurred_on plus optional aware
   occurred_at, with no UTC-date equality constraint, synthesized time or historical
   recomputation. Row timestamps remain explicit-write metadata, not an audit trigger.
5. **Void/transfer meaning:** void retains the recorded values, later totals exclude
   it, and a future void write changes only status/updated_at. No restoration API or
   DB transition/history enforcement in PEI-022. A transfer is one directional
   observation excluded from future income/spending regardless of pairing; no
   linkage column, automatic second leg or balancing claim.
6. **Same-ledger method FK:** add the nonpartial unique pair index to the accepted
   PaymentMethod schema and the optional MATCH SIMPLE composite FK with no cascade.
   Historical inactive references remain valid; new-selection eligibility stays
   with PEI-024. Creator membership is not a historical FK requirement.
7. **Indexes/migration:** approve the two transaction lookup indexes in §10 and one
   additive 20261006_0004 revision after 20261005_0003, with no backfill. Downgrade
   removes transactions and the new parent index only, preserves all predecessor
   data, and is explicitly destructive to transaction data rather than a safe
   populated-production rollback.

Two requirements accompany planning: reconcile the predecessor explicitly before
execution as recorded at the top of this document, and retain the stored-value
versus original-input currency distinction in §5 and its PostgreSQL tests. There
are no open design decisions. The [implementation plan](../plans/2026-10-06-pei-022-transaction-schema.md)
requires separate approval; PEI-023+ work remains outside this ticket.

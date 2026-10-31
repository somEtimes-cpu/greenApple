# PEI-023 — Transaction Allocation

Status: Proposed design for approval. No implementation or implementation plan.
Date: 2026-10-06.
Accepted predecessor: **10c5c1cd6b2b52d83227e2ed56fd622cb6025e33**.

The main checkout is on `pei-023-transaction-allocation`, based on the exact
accepted PEI-022 commit. This document uses that committed implementation and
its authority. PEI-022 is accepted by the user's instruction despite historical
documents retaining their pre-acceptance wording. Its documented LOW finding
about the membership-removal snapshot remains deferred. This ticket neither edits
that predecessor test nor incorporates the excluded PEI-021 correction.

## 1. Scope and inspected authority

PEI-023 establishes canonical allocation persistence and one internal, composable
allocation-set replacement primitive. A Transaction records the financial fact;
its allocations explain how that magnitude is classified. Itemization answers
what was purchased and remains separate. There is no canonical category_id on
Transaction and no allocation HTTP resource.

Authority read at the accepted baseline:

- [AGENTS.md](../../../AGENTS.md), [CODEX_START_HERE.md](../../../CODEX_START_HERE.md),
  [DESIGN.md](../../../DESIGN.md) §§11, 13–14, 32,
  [V1_ENGINEERING_SPEC.md](../../../V1_ENGINEERING_SPEC.md) §§6.13–6.17, 9, 15, 23,
  [SECURITY.md](../../../SECURITY.md), and
  [IMPLEMENTATION_PLAN.md](../../../IMPLEMENTATION_PLAN.md), PEI-023–025.
- Accepted PEI-020 [design](2026-10-04-pei-020-category-schema-api-design.md),
  [plan](../plans/2026-10-04-pei-020-category-schema-api.md),
  [ADR-0005](../../adr/0005-pei-020-customizable-defaults.md),
  [category guide](../../testing/categories.md), [validation](../../validation/pei-020.md),
  Category model, category service, manifest and fallback checker.
- Accepted PEI-021 [design](2026-10-05-pei-021-payment-method-schema-api-design.md),
  [plan](../plans/2026-10-05-pei-021-payment-method-schema-api.md),
  [ADR-0006](../../adr/0006-pei-021-ledger-payment-methods.md),
  [guide](../../testing/payment-methods.md), [validation](../../validation/pei-021.md).
- Accepted PEI-022 [design](2026-10-06-pei-022-transaction-schema-design.md),
  [plan](../plans/2026-10-06-pei-022-transaction-schema.md),
  [ADR-0007](../../adr/0007-pei-022-transaction-schema.md),
  [validation and review disposition](../../validation/pei-022.md),
  [guide](../../testing/transactions.md),
  [Transaction model](../../../backend/app/models/transaction.py),
  [amount binding](../../../backend/app/db/transaction_amount.py),
  [migration](../../../backend/alembic/versions/20261006_0004_transactions.py),
  and transaction test ownership/privacy support.
- PEI-013's [authorization design](2026-09-30-pei-013-ledger-authorization-design.md)
  and implementation; PEI-014's [tenant-isolation guide](../../testing/tenant-isolation.md)
  and committed scenario/identity helpers.

| Topic | Already required | PEI-023 recommendation or deliberate deferral |
|---|---|---|
| Table | V1 §6.15 specifies ten columns, including source, confidence, user_confirmed and both timestamps. | Implement those fields; they are existing authority, not speculative AI additions. No AI pipeline accompanies them. |
| Identity/ownership | UUID PK and direct ledger_id are explicit in V1. | Keep UUID identity and add structural same-ledger composite FKs. |
| Money | NUMERIC(19,4), Decimal; V1 currently says allocation amount >=0. Transaction permits zero. | Propose positive allocation rows and an empty set for zero Transactions. This tightens the allocation CHECK and needs explicit approval/ADR. |
| Exact sum | DESIGN §13.3 says allocations always cover the inflow/outflow magnitude; V1 expressly assigns this to the service layer. | Validate under the parent lock; no aggregate trigger or stored total. |
| Unknown money | Unclassified must preserve money whose classification is unknown. | Caller supplies an exact balanced set, including explicit Unclassified where needed. No universal automatic remainder policy. |
| Remainder automation | V1's proposal validation permits automatic Unclassified only when explicitly approved for that flow. | Defer flow-specific filling to the owning capture/CRUD design. This primitive rejects both under- and over-allocation. |
| Provenance source | DESIGN proposes default_unknown; V1 specifies default_unclassified. | Use the concrete V1 enum and record that spelling resolution in an ADR; no alias or second stored value. |
| Itemization | Items and allocations have separate purposes; items are optional. | One canonical row per transaction/category; no item table or item FK. |
| Atomic save | V1 §15 requires transaction fields and allocations validated atomically. | Caller owns one outer transaction; allocation primitive never commits independently. |
| Lifecycle/eligibility | Categories may be inactive; direction is immutable through PEI-020 API; system fallback is protected. | Validate selection here and preserve historical references; precise retention rule in §7. |
| Product APIs | PEI-024 owns transaction CRUD; PEI-025 owns entry UI. | No transaction/allocation routes, nested HTTP contract, UI or standalone transaction CRUD service now. |

No TransactionAllocation table/service currently exists. Registered financial
parents are the accepted sixteen-column Transaction and Category. Both have global
UUID PKs and ledger_id, but neither has the `(ledger_id, id)` pair key required by
the proposed allocation FKs. Alembic head is **20261006_0004**. The PaymentMethod
pair index added by PEI-022 is unrelated and must remain intact.

## 2. Canonical schema and identity

Table: **transaction_allocations**, exactly the V1 ten columns:

| Column | Proposed persistence contract |
|---|---|
| id | UUID PK; application-generated UUID4. Never a client authority field. |
| ledger_id | UUID NOT NULL; direct Ledger FK, NO ACTION. |
| transaction_id | UUID NOT NULL; composite FK with ledger_id to Transaction. |
| category_id | UUID NOT NULL; composite FK with ledger_id to Category. |
| amount | NUMERIC(19,4) NOT NULL; Decimal binding; proposed CHECK amount >0 AND amount <=999999999999999.9999. |
| source | VARCHAR(32) NOT NULL; constrained enum, no inferred/default source. |
| confidence | NUMERIC(5,4) NULL; CHECK NULL or finite stored value between 0 and 1 inclusive. |
| user_confirmed | BOOLEAN NOT NULL DEFAULT false. |
| created_at | TIMESTAMPTZ NOT NULL DEFAULT now(). |
| updated_at | TIMESTAMPTZ NOT NULL DEFAULT now(); explicit updates for actual changes. |

`AllocationSource` has exactly `user`, `model`, `learned_rule`, `item_rollup`,
`default_unclassified`. Use lowercase-valued Python enum/constrained VARCHAR in
the same non-native-enum style as PEI-022. Reject `default_unknown`, unknown and
case-mismatched values. There are no source workflows or claims that this enum
authenticates the origin of arbitrary privileged SQL.

Keep the explicit UUID required by V1. A category retained in a replacement keeps
its allocation UUID; removing and later re-adding it creates a new UUID. This gives
current rows stable identity without inventing audit history or future item links.
The natural transaction/category uniqueness rule supplements the PK (§3); it does
not replace the specified UUID with a composite PK. Future references must define
their own lifecycle before relying on allocation removal behavior.

No currency, direction, kind or status is duplicated. Those are inherited from the
Transaction. No percentage, label, notes, category-name snapshot, item/evidence ID,
AI payload, version, allocation creator FK or per-row inactive/void flag is added.
Transaction.created_by_user_id remains provenance for the financial fact; source
and user_confirmed are not the identity of the latest editor. Future transaction
audit semantics remain necessary and are not simulated by timestamps here.

Confidence is optional classification metadata, not money, permission or truth.
The internal input accepts only finite Decimal in [0,1], exactly representable at
four places, or None; no float/string coercion. A NULL confidence remains unknown,
not 0 or 1. No requirement ties source=user to confidence=1 or user_confirmed=true.
The DB protects the stored interval; NUMERIC coercion cannot prove original input.
No separate confidence framework/type library is needed.

## 3. Structural tenant integrity and indexes

Add two narrowly scoped, nonpartial parent unique indexes:

- **ux_transactions_ledger_id_id** on transactions(ledger_id, id).
- **ux_categories_ledger_id_id** on categories(ledger_id, id).

These are explicit PEI-022 and PEI-020 schema extensions owned by PEI-023. Existing
global PKs already make their values unique; the pair indexes expose the precise
referenced keys. Preserve all existing indexes/CHECKs, especially category
ledger/lower-name uniqueness and Transaction's payment-method relationship.

Allocation has these immediate, nondeferrable, MATCH SIMPLE foreign keys, all
NO ACTION on delete/update:

| Child columns | Parent |
|---|---|
| ledger_id | ledgers.id |
| ledger_id, transaction_id | transactions.ledger_id, transactions.id |
| ledger_id, category_id | categories.ledger_id, categories.id |

Both pair components are NOT NULL. No redundant global-only transaction/category
FK is used as a substitute. An allocation in A cannot reference either parent in
B through ORM, service or ordinary constraint-enforced direct SQL. Membership
authorization remains independent; a valid relationship does not grant access.

Canonical uniqueness: **ux_transaction_allocations_ledger_transaction_category**
on `(ledger_id, transaction_id, category_id)`. All columns are non-null. Reject
duplicate category inputs rather than merging them implicitly: duplicates can
also disagree about source/confidence/confirmation. Future item rollups must
produce one explicit total per category before entering this primitive.

The unique index serves ledger/transaction set loads, replacement and the
Transaction referencing-side FK lookup. Add only
**ix_transaction_allocations_ledger_category** on `(ledger_id, category_id)` for
Category referencing-side checks and the specified later category-based reporting
access. Together their leading ledger column covers direct-ledger FK lookups.
No separate transaction-only, amount, timestamp, source or confidence index; no
pair index on allocation(ledger_id,id) until an actual child reference needs it.

Parent deletion/rekey/move must fail while referenced; it must not erase or
retarget allocations. NO ACTION is chosen for financial integrity, not cleanup
convenience. Transaction has no product hard-delete operation. SQL can still delete
unreferenced rows; these constraints are not an immutable-history system.

PostgreSQL supports composite references to suitable unique keys; a row CHECK
cannot safely enforce an aggregate over siblings or mutable facts from another
table. [PostgreSQL constraints](https://www.postgresql.org/docs/17/ddl-constraints.html).

## 4. Money, zero and exact arithmetic

Reuse **TransactionAmount unchanged** for the allocation amount column. Its
transaction-oriented name is acceptable for this narrow reuse; renaming its module,
introducing a general money package or modifying PEI-022's behavior is unnecessary.
It already enforces Decimal-only supported binds, finite bounds, exact four-place
representability and independence from ambient Decimal context.

The proposed allocation row CHECK further requires strictly positive stored money.
Thus rows range from **0.0001 to 999999999999999.9999**. Negative, zero, NaN,
infinite, NULL or overflow rows fail their appropriate boundary. TransactionAmount
still accepts canonical zero for Transactions; zero on a directly bound allocation
reaches the allocation CHECK. The allocation primitive rejects zero before DML.
Accept redundant trailing zeros when the value is exactly representable; never
round nonzero excess digits or use a binary-float epsilon.

**Zero Transaction → empty allocation set.** Empty sum is Decimal zero. An empty
set for positive money fails; any explicit zero row fails rather than being silently
dropped. This avoids a meaningless zero Unclassified row and lets a future amount
edit to zero atomically remove its allocation set. The tightened allocation CHECK
is an explicit proposed amendment to V1 §6.15's >=0, not an already-approved fact.
Transaction's own non-negative policy is unchanged.

For n validated amounts, sum under a fresh local Decimal context with precision
at least `19 + len(str(max(n, 1)))`, independent of ambient precision/rounding.
Each input has at most nineteen significant digits at scale four; this precision
also accommodates an overlarge sum of all inputs before rejecting it. Do not use
float logarithms or arithmetic to select precision. Compare equality to the locked
Transaction.amount exactly. The post-write stored-set check uses exact PostgreSQL
NUMERIC sum, with NULL aggregate on an empty set treated explicitly as zero.
Decimal arithmetic uses a precision-bearing context; constructing Decimal inputs
alone does not make arbitrary sums context-independent.
[Python Decimal contexts](https://docs.python.org/3.12/library/decimal.html).

Raw SQL remains a separate boundary: NUMERIC may round before CHECK, including
rounding an excess-scale positive value into an allowed magnitude. The positive
CHECK rejects a tiny value rounded to zero, but does not establish original scale
or Python type. PostgreSQL is authoritative; SQLite numeric round trips are smoke,
not precision evidence. Future PEI-024 wire parsing must reject bad original input
before persistence, just as it must for Transaction and CHAR currency.

## 5. Exact balancing and Unclassified

**Recommendation: the caller supplies a complete, exactly balanced set.** Both
under-allocation and over-allocation raise a fixed allocation_total_mismatch domain
error. No epsilon, automatic scaling, silent dropping, rounding or residual penny
adjustment. The Transaction amount is authoritative; the primitive never changes
it to fit supplied allocations.

For a 100 purchase, Grocery 65 + Home 20 is rejected. Grocery 65 + Home 20 + an
explicit Unclassified 15 is accepted when references/eligibility are valid. For a
positive completely unknown classification, the caller can supply one Unclassified
row for the whole magnitude. The amount is never omitted from classification merely
because future receipt/item extraction is incomplete.

Why not automatically fill the remainder here: this is a general financial save
primitive used for deliberate edits as well as future capture. Filling every short
set could hide omitted rows or caller bugs. V1 specifically makes such filling a
flow-dependent product decision. Future capture/PEI-024 may propose an explicit
defaulting contract, resolve the ledger's actual protected fallback and construct
the full set **before** invoking this primitive. No such resolver or automation is
introduced now, and no caller may interpret an empty positive set as shorthand.

Inputs identify categories by UUID, never names. Selecting the system fallback
uses its actual stored ID. For a selected system row, a selected row occupying the
reserved fallback name, or source=default_unclassified, require the existing
manifest-derived fallback identity
properties: reserved case-insensitive name, is_system=true, is_active=true,
direction_scope=both. V1 has one system category. source=default_unclassified on
an ordinary category is invalid; an explicit user selection of the real fallback
may use source=user. An ordinary category with the reserved name inserted through
privileged SQL cannot impersonate that fallback. Derive properties from
SYSTEM_FALLBACK, not a copied seed list
or an arbitrary client label. A missing referenced ID remains the same not-found
as a foreign ID; a selected incompatible fallback is a state conflict, never repair.

No global fallback lookup/check occurs for an exactly balanced ordinary set, and
no default row is recreated. An unrelated missing fallback remains governed by
the existing `/me` corruption policy. Do not call the owner-only provisioning
checker from an editor allocation operation or change graph classification to
make a ledger eligible. PEI-020's established no-repair rule remains unchanged.

### Integrity mechanism considered

| Approach | Decision |
|---|---|
| Parent-lock service validation and one outer commit | **Recommended**, matching V1's explicit service-layer requirement and future atomic saves. |
| Deferred aggregate constraint triggers on allocations and parent edits | Could protect additional direct writes, but adds trigger/lock/transition/dump/legacy-state complexity and is not needed for the supported write contract. Not included. |
| Stored allocation-total column | Duplicates derived state and still needs synchronization; not included. |

The DB guarantees row values, uniqueness and same-ledger references. The primitive
guarantees exact balance and category eligibility for supported writes. Privileged
SQL, raw model writes bypassing the primitive, or a caller changing amount afterward
can violate aggregate/direction eligibility; no trigger secretly prevents that.
This limit must remain explicit in documentation and acceptance evidence.

## 6. Internal contract and outer transaction ownership

One production write entry point, conceptually:

```text
replace_allocations_in_transaction(
    *, access: LedgerAccess,
    connection: sqlalchemy.Connection,
    transaction_id: UUID,
    allocations: tuple[AllocationInput, ...]
) -> AllocationSetResult
```

This is an internal interface definition, not code or a public request DTO.
`AllocationInput` contains category_id, amount, source, confidence and
user_confirmed. Source and confirmation are explicit caller decisions;
confidence may be None. Strict immutable input records reject unknown fields and
coercion. No ledger/user/allocation ID, role, timestamps or name is accepted.
Primitive validation still protects direct internal calls; a type annotation alone
is not a money or authorization check.

`AllocationSetResult` is immutable: ordered detached allocation records plus a
changed boolean. Records contain id, category_id, amount, source, confidence,
user_confirmed, created_at and updated_at. They are private application data with
redacted diagnostic representations. No ORM entities or lazy-loaded relationships
escape. **The result is provisional until the caller's commit succeeds.** Returning
it does not authorize construction/emission of an HTTP success.

Require editor minimum role using PEI-013's existing explicit role check; owner
includes editor. Do this before resource queries. `access.ledger_id` is the only
ledger authority. Future HTTP must obtain access through real PEI-011 verification
and a fresh PEI-013 membership lookup; never a request role/user ID, durable cached
context or JWT role claim. No second membership query/cache or auth redesign is
introduced inside the allocation primitive. PEI-013's next-request revocation and
in-flight limitation remain unchanged.

### Why an active Connection, not a transaction-owning Session service

Accepted category/payment services already use Core Connection operations inside
their Session-owned transaction. This primitive consumes that inner connection,
without their independently committing wrapper. It avoids ORM autoflush and stale
identity-map reads and makes the future caller's executed Transaction update visible.
There is no general UnitOfWork/repository/context framework or standalone committing
allocation wrapper. Tests supply an outer transaction just as PEI-024 will.

Preconditions:

- A live PostgreSQL connection in one active root transaction; no active nested
  savepoint and no DBAPI AUTOCOMMIT mode. Reject missing/closed/incompatible context
  with a fixed caller-contract error before allocation DML.
- READ COMMITTED / READ WRITE. The owner establishes this, UTC and transaction-local
  lock_timeout=5s / statement_timeout=10s before its first resource query, preserving
  the accepted resource transaction policy. The primitive verifies the actual
  isolation/read-write characteristics; it does not reset an already-used transaction.
- Check actual driver autocommit as well as SQLAlchemy transaction state. A logical
  Connection.begin under DBAPI autocommit does not provide a database atomicity/lock
  guarantee. This is a supported PostgreSQL/psycopg contract, not a new driver adapter.
- All caller Transaction changes are already executed/flushed on this same connection
  under the prescribed parent lock. The primitive never flushes an arbitrary Session
  or accepts a detached Transaction object as current truth.

The primitive never begins, commits, rolls back, closes, or opens a second connection;
it creates no internal savepoint. SQLAlchemy's autobegin and DBAPI autocommit are
distinct, so transaction existence must not be inferred from a successful execute.
[SQLAlchemy connection and autocommit semantics](https://docs.sqlalchemy.org/en/20/core/connections.html#understanding-the-dbapi-level-autocommit-isolation-level).

Any failure must escape the caller's outer transaction and roll it back. A caller
must not catch allocation failure inside that transaction and commit earlier parent
edits, nor write amount/direction again after successful validation without repeating
the primitive. These are mandatory supported-write rules. This small primitive
cannot make arbitrary Python callers or privileged SQL incapable of bypassing them.
There is no hidden rollback-only framework; PEI-024 must prove its concrete outer
error/commit boundary when that service exists.

## 7. Category eligibility and historical retention

For every requested category, resolve only `(access.ledger_id, category_id)`.
Load no foreign category to diagnose a miss. Under its row lock, require:

| Transaction direction | Allowed category direction_scope |
|---|---|
| outflow | outflow or both |
| inflow | inflow or both |

This check applies to every kind, source and status; adjustment is not a bypass.
Category.direction_scope is immutable through PEI-020's API, but the primitive
still validates it. The FK does not include mutable scope/active flags. Privileged
updates that bypass category service can invalidate historical semantic eligibility;
there is no cross-table CHECK pretending otherwise.

**New categories and changed allocation rows must use active categories.** Existing
inactive references survive deactivation and historical reads. For whole-set edits,
allow an inactive category only when its current allocation is retained **unchanged**:
same amount, source, confidence and user_confirmed. Preserve that row's ID and both
timestamps. This allows future unrelated Transaction edits without forcing financial
recategorization because a category was subsequently retired.

An inactive row may be omitted from the replacement; it is then removed from the
current allocation set. Adding it again, changing its amount/provenance, or changing
confirmation while inactive fails. Reactivation through the existing Category API
can make it selectable again; allocations never reactivate it. Direction eligibility
still applies to retained inactive rows, so a future parent direction edit cannot
carry an incompatible old category through this exception.

Deactivating a Category after a successful allocation save does not mutate or delete
allocation rows. This is expected history, not a broken invariant: active state is
selection eligibility at serialization, not a perpetual requirement for references.
Selected malformed system fallback rows never use the inactive retention exception.

## 8. Locking, replacement and concurrency

The replacement is a **whole-set semantic operation**, applied as a scoped diff:

1. Check role and caller transaction contract; validate strict input values and
   reject duplicate category IDs without doing allocation writes.
2. SELECT Transaction by id **and access.ledger_id FOR UPDATE**. Read its amount and
   direction from that locked database row, not from an earlier load/client payload.
   A missing/foreign Transaction has the same fixed not-found failure.
3. Read the current allocation set scoped by both ledger and transaction. All
   supported allocation writers hold this parent lock, so no independent child-row
   lock protocol is needed. No unscoped session.get or ownership-after-fetch pattern.
4. Resolve requested category rows, scoped to the ledger and ordered by category
   UUID, **FOR SHARE**. Lock then inspect active/scope/system properties. Do not filter
   out inactive rows before distinguishing valid unchanged retention.
5. Validate category eligibility and exact prospective sum against the now-current
   parent amount. Missing/foreign references and invalid sets fail before child DML.
6. Delete only omitted scoped rows; update retained changed rows; insert new rows
   with generated UUIDs. Retain unchanged rows entirely. UPDATE/DELETE include ledger,
   transaction and target allocation identity. No public row-level mutation helpers.
7. Read the stored scoped result, compare exact intended row content and total, and
   construct detached ordered records. A postcondition mismatch is an internal
   failure requiring outer rollback, never a success with a warning.
8. Return the provisional result. All locks remain held until the caller ends the
   one outer transaction. Only confirmed outer commit publishes the set.

The core lock order is **Transaction → requested Categories in ascending UUID order
→ allocation DML**. No ledger-wide lock. Future PEI-024 locks the same Transaction
before changing amount/direction or invoking this primitive. No path may lock a
Category and then reach back for a Transaction. Current Category operations lock
only Category and never Transaction, so they do not add a reverse dependency.
No bulk multi-Transaction operation is added; a future one must design deterministic
parent ordering before composing several replacements.

FOR SHARE matters: it conflicts with ordinary category updates, while FOR KEY SHARE
alone would not prevent a non-key active-flag change. Share holders can coexist,
allowing two different Transactions to select the same Category concurrently.
[PostgreSQL row-lock modes](https://www.postgresql.org/docs/17/explicit-locking.html).

Two same-Transaction replacements serialize. The second waits for the first to end,
then reads current parent and allocation state and applies its full desired set.
The last successful serialized replacement wins; no ETag or lost-update detection
is implied. A READ COMMITTED locking read waits and handles the updated row after
the blocker finishes. [PostgreSQL READ COMMITTED behavior](https://www.postgresql.org/docs/17/transaction-iso.html).

If an amount editor commits 120 with balanced allocations while a replacement for
100 waits, the waiting replacement must see 120 and reject its stale 100 set. If
the 100 replacement commits first, the amount editor must acquire the same lock
and replace against 120 before its own commit. Neither supported ordering commits
120 with a set totaling 100. Same-transaction own writes are visible to the primitive.

If category deactivation commits first, new selection waits, sees inactive and
fails. If selection holds its share lock first, deactivation waits until the whole
save commits; it can then succeed while preserving history. No universal active-at-
all-future-times promise is made. Selection of different Transactions/ledgers can
progress independently except for genuine shared-category changes.

## 9. Composition, failures and timestamps

The future transaction operation must have this single commit boundary:

```text
fresh verified identity / editor-minimum membership → LedgerAccess
  begin resource transaction; establish actual transaction settings
    create Transaction OR lock existing scoped Transaction
    execute parent amount/direction/other permitted changes
    replace_allocations_in_transaction on that same connection
    use result.changed when computing aggregate updated_at behavior
    validate/materialize detached aggregate response
  COMMIT once
  construct/emit HTTP success only after confirmed commit
```

This defines a dependency PEI-024 must honor, not a transaction API implementation.
A newly inserted Transaction is visible to this connection; the same primitive can
lock and allocate it before its first commit. Existing updates use current typed
amount binds. Invalid allocation input, unavailable locks, constraint failures or
postcondition failures roll back both parent changes and all allocation changes.
Rollback after a successful primitive call must also undo the entire replacement.

The primitive's return may precede commit, intentionally. It must not serialize an
HTTP success, emit a durable event, update a global cache or otherwise publish
provisional data. A failed/uncertain commit is handled by the outer operation with
no automatic mutation replay or compensating delete. A lost commit acknowledgement
may leave the entire operation committed; it cannot justify claiming no write occurred.

Exact same complete input is a no-op after revalidation: IDs/timestamps/content
remain stable and changed=false. For retained changed rows, preserve id/created_at
and set updated_at using statement_timestamp(). New rows get both defaults; removed
rows leave the canonical set. Physical child deletion here is part of an explicit
replacement, not deletion of the parent financial fact or an audit-history promise.
Retained-row updates affect only amount/source/confidence/confirmation and updated_at;
they never reparent or change its category key. Choosing a different category means
removing one canonical row and creating another. Privileged SQL identity changes
remain subject to relational constraints, not a new immutability trigger.
No automatic timestamp trigger. Parent Transaction.updated_at is the future outer
operation's responsibility; the primitive changes no parent field itself.

Internal failure categories are fixed and payload-free:

| Condition | Internal outcome |
|---|---|
| Insufficient access role | Existing InsufficientLedgerRole, before resource SQL. |
| No scoped parent | Transaction-not-found, identical for missing and foreign. |
| Requested category absent in this ledger | Category-not-found, identical for missing and foreign. |
| Malformed typed data / duplicate category / zero row | Invalid allocation input. |
| Total differs from current locked amount | Allocation total mismatch. No actual/expected amounts in the message. |
| Inactive new/changed row or wrong scope | Category ineligible. No private category metadata. |
| Selected system fallback is incompatible | Allocation state conflict; never repair. |
| Wrong transaction context | Fixed caller-contract error; no driver/URL repr. |
| Unexpected post-write contents | Internal invariant failure and outer rollback. |

No HTTP status or envelope is introduced. PEI-024 must map these behind PEI-011/013
authentication/authorization, preserving private not-found behavior. Input failure
must not expose foreign existence. DB exceptions reach the outer rollback boundary;
only the existing narrow database_unavailable classifier may later label known
availability conditions. Unknown FK/unique/CHECK/programming defects are not all
503s or user conflicts. No error logging of SQLAlchemy exceptions/params/locals.

## 10. Read behavior, status and transaction kinds

The primitive returns the complete canonical set ordered by **category UUID ASC**.
Uniqueness makes this deterministic without category-name joins or an allocation
sort_order column. It is internal stable order, not a financial/display ranking.
Renaming/reordering Category does not alter allocation identity or money. Future
UI may apply the approved Category display order independently.

No standalone production allocation reader or transaction-owning wrapper is needed
now. Private scoped loading for replacement and its result is sufficient. PEI-024
will compose list/detail reads and must read parent plus allocations consistently;
separate READ COMMITTED statements straddling another commit can combine different
versions. It must choose an aggregate snapshot strategy, not assume opening a
transaction alone fixes that. No pagination for allocations is designed here.

| Transaction case | Allocation rule |
|---|---|
| purchase / outflow | Positive set exactly balances, using outflow/both categories. |
| income / inflow | Same invariant, using inflow/both. |
| refund or reimbursement / inflow | Categorizes this inflow itself, using inflow/both; no propagation back to original expense categories. |
| adjustment, either direction | Same balancing and category-scope rules; no exception. |
| transfer, either direction | Same balancing and direction-scope rules. Explicit Unclassified is allowed, not mandatory. Future reports exclude transfers by kind regardless of these categories. |
| any kind with zero amount | Empty set; no special Unclassified zero row. |
| voided Transaction | Existing allocations remain persisted. Schema/primitive validity is status-neutral; user-facing edit/restore policy belongs to PEI-024. |

DESIGN's invariant applies to inflows/outflows without a transfer exception. A
uniform balanced transfer representation avoids a later kind edit leaving a hidden
uncategorized magnitude. Categorizing a transfer does **not** make it income or
spending. No pairing column, automatic two-sided entries, account/location model,
balancing across transfers or reporting behavior is implemented.

A future void operation updates the parent status/timestamp and leaves allocations
alone. There is no deletion hook or child void flag. The low-level primitive does
not decide whether a user may edit a voided Transaction: that is deliberately an
outer transition policy. It can be invoked on either status by trusted internal
code and enforces the same invariants. This does not authorize a future voided-edit
API. Refund/reimbursement relations, partial limits and adjusted spending remain
their own future tickets; the source enum introduces none of those workflows.

## 11. Migration and existing data

Proposed revision **20261006_0005**, exact down_revision **20261006_0004**.
Add both parent unique pair indexes, then the allocation table with its PK, three
FKs, positive finite money/source/confidence CHECKs, unique transaction/category
index and category lookup index. Model metadata and migration must agree. Use
ordinary transactional PostgreSQL DDL, not a concurrent-index rollout framework.

No allocation backfill, Transaction rewrite, default category restoration, method
initialization or provenance inference. Parent PKs already guarantee that the new
pair indexes are unique. No change to PEI-020 names/scopes/system protections,
PEI-021 optional Cash or PEI-022 money/currency/status/payment semantics.

**Existing positive Transactions can initially have no allocations after upgrade.**
PEI-022 was a persistence milestone and has no posting API. No-backfill therefore
does not establish a database-wide balanced-history invariant. A later explicit
supported save must provide a complete valid set; the primitive may replace an
unbalanced predecessor set with that validated set. It does not manufacture one
on migration/read or silently repair financial data. This limitation must not be
hidden by a claim that every stored legacy Transaction is already balanced.

Downgrade removes transaction_allocations and its owned objects, then only
ux_categories_ledger_id_id and ux_transactions_ledger_id_id. Preserve all predecessor
tables, rows, original indexes/CHECKs/FKs/defaults, including the PEI-022 PaymentMethod
pair index. No CASCADE and no predecessor migration rewrite. Dropping populated
allocations destroys classification/provenance; it is disposable-test/forward-
correction tooling, not a safe operational rollback after financial use.

SQLite must support migration/model smoke and FK-enabled same-ledger smoke using
portable CHECKs/nonpartial unique indexes. PostgreSQL alone proves money, row locks,
transaction settings, schema preservation and acceptance. Pin historical predecessor
tests to their named revisions; update current-head expectations separately without
filtering new objects out of full metadata parity.

## 12. Acceptance: financial and tenant correctness

These are required proofs for later implementation, not a plan or executed results.
Use actual guarded PostgreSQL, exact committed A/B scenarios, zero required
skips/xfails, lint/type checks and existing backend regressions. No production or
test-only allocation HTTP route is necessary. No SQLite substitute for acceptance.

### Schema and money

- Exact ten columns, nullability, defaults, enums, UUID generation, timezone metadata,
  named constraints and full migration/model parity.
- Normal create_app route/OpenAPI inventory is identical to the predecessor; no
  transaction/allocation/probe routes or UI. The only new table is allocations,
  without item/evidence/proposal/relation placeholders.
- Composite Transaction and Category FKs independently reject both cross-ledger
  directions on INSERT and UPDATE, including changes to allocation.ledger_id.
  Exercise ordinary active/inactive and system Unclassified categories, confirmed
  and voided Transactions. Global UUID existence is insufficient.
- DB rejects duplicate transaction/category rows, invalid source including the old
  default_unknown spelling, invalid confidence bounds/NaN, NULL required fields,
  zero/negative/nonfinite/overflow allocation money and dangling parent keys.
- Typed ORM/Core Decimal round trips, minimum quantum/max, redundant trailing zeros,
  unsupported input types and nonzero excess scale. Explicitly characterize raw
  NUMERIC rounding. Primitive sums remain exact under changed ambient context,
  including many rows and an over-total sum beyond a single column's maximum.

### Primitive and composition

- Exact full balance succeeds; under/over/empty-positive/zero-row/duplicate sets
  fail without side effects. Zero parent with empty input succeeds. Explicit
  Unclassified balances unknown money; missing remainder is rejected rather than
  filled. Invalid/missing fallback is not repaired or initialized.
- Full replace, retain/change/remove/add categories; stable retained IDs/created_at;
  actual updated_at changes only; exact repeated input is a no-op; order is stable
  across input permutations and category metadata edits.
- Direction compatibility for both directions and all legal PEI-022 kinds/statuses.
  New/changed inactive selection fails; unchanged inactive retention succeeds;
  removing it succeeds; re-add fails until independently reactivated.
- One outer transaction creates parent plus set and commits once. Another changes
  parent amount/direction and set atomically. Fail input/category/DML/postcondition
  stages and assert exact predecessor state after outer rollback. Raise after a
  successful primitive return and prove that parent/child work still rolls back.
- Primitive emits no begin/commit/rollback/close or HTTP success. Reject inactive,
  nested, READ ONLY, wrong-isolation and actual DBAPI AUTOCOMMIT connections. Verify
  actual transaction characteristics, not merely a mock of setting statements.
- Observe old/new aggregate in one consistent observer statement before/after the
  outer commit; no committed intermediate allocation set or half-saved parent.
  Test commit failure/uncertainty with a test-local owner, without adding a product
  transaction service or claiming a PEI-024 HTTP commit boundary has been tested.

### Tenant and role boundary

- A/A and B/B replacements succeed; A access plus B Transaction ID and the reverse
  yield the missing-parent outcome. A authorized Transaction plus B Category ID
  and the reverse yield the missing-category outcome. Compare fixed errors and
  full unchanged state, not only failure presence.
- Same metadata/category names never merge tenants. Viewer is denied before resource
  SQL; editor and owner perform valid replacements. Privilege elsewhere grants
  nothing here; shared-ledger permission comes from its own membership.
- Service-level acceptance obtains real verified identities with local signing and
  mocked JWKS, then actual fresh PEI-013 access in its separate clean Session.
  No mocked membership success. A committed role downgrade/revocation is applied
  before the next fresh access resolution with the same token; denial leaves the
  new resource state unchanged. This is not a new HTTP authorization claim or a
  correction to PEI-022's deferred historical membership-removal coverage finding.
- Existing real Category API deactivation/reactivation preserves the entire parent
  and allocation rows. Use before/after snapshots around that category operation;
  system Unclassified remains protected. Parent voiding preserves allocations.
  Referenced parent deletion/rekey fails without cascade or retargeting.

### Deterministic concurrency

1. Hold first same-Transaction replacement before outer commit. Observe the second
   backend blocked on the actual parent lock before releasing it. Then assert a
   complete winning set and exact balance, never a mixture or duplicate rows.
2. Gate amount/direction update versus replacement in both orders. The waiter reads
   the committed new parent values; stale amounts/scopes fail, with no partial write.
   The test-local amount editor follows the future composition contract only.
3. Gate real Category deactivation against new selection in both orders; observe
   blocking on the Category row. A retained inactive row has a separate passing
   case. Different Transactions sharing an unchanged Category can progress together.
4. Child INSERT versus each parent DELETE/rekey, child-first and parent-first, must
   not both commit a dangling/wrong-ledger relationship. Verify PostgreSQL FK waits,
   final state and fixed loser classification independently of service prechecks.
5. An unrelated user's independent Transaction progresses while a holder is gated,
   proving absence of an accidental ledger/global serialization lock.

Use events/barriers, independent observer connections, pg_blocking_pids, bounded
timeouts and finally release/join/rollback. A started worker or elapsed sleep is
not proof of overlap. Restore exact test-only parent key changes before cleanup.

## 13. Privacy, test ownership and sensitivity

Amounts, allocation/transaction/category/ledger/user UUIDs, category names, joined
merchant/source/notes, payment metadata, database URLs, SQL parameters and auth
payloads stay out of committed evidence and ordinary diagnostics. No new persistent
audit table/outbox or raw financial logging. Future user-facing transaction mutation
audit requirements remain with the future operation boundary.

Reuse PEI-022's accepted transaction-local structural patterns, extending only what
allocation tests need: complete private snapshots, redacted repr, harmless case-label
parametrization, protected work/cleanup frames, fixed outer failures after unwinding,
and redacted transitive pytest fixture arguments. Preserve exact all-field equality;
never omit financial columns to make output safe. Expected bind/SQLAlchemy errors
can retain statements/parameters even when their message is sanitized.
PEI-022's existing database snapshot helper does not include allocations. An
allocation-local complete snapshot must add all ten allocation fields and retain
all predecessor fields; reusing only the old parent snapshot is insufficient.

Native child controls must cover actual primitive/SQL/migration callers, stdout,
stderr, captured logs, long/full traceback, --showlocals, untruncated arguments and
complete JUnit, including successful case names/callspecs. Clear both pytest logging
buffers when needed. Scanner/capture frames must finish before assertions can expose
their own sentinels; scan UUID canonical/hex and monetary/scalar forms without
incidental numeric-substring false positives. Owner-only temporary reports are
deleted in finally. No real financial data or host/debugger protection claim.

### Exact ownership

Reuse function-scoped tenant scenarios and transaction/payment factories. Allocation
test setup records exact generated allocation IDs only after confirmed outer commit.
Rows inserted by the primitive are known from its provisional result, but ownership
is not finalized merely because the function returned. On rollback, discard the
pending keys; uncertainty fails cleanup closed. Track any definitely committed
creations before a later assertion can fail, and do not adopt preexisting retained
rows merely because they appear in a result.

Cleanup is allocations → transactions → payment methods/categories → memberships/
ledgers/users. Delete exact created IDs, never everything reachable through a
Transaction or matching an amount/category name. Unexpected unowned references fail
cleanup rather than broadening it. Independent scenarios must preserve each other's
rows. There is no HTTP allocation-creation receipt/witness problem because there is
no POST endpoint; internal setup knows its generated IDs/confirmed commit boundary.

### Required sensitivity controls

| Disposable defect in actual production constraint/primitive | Intended regression |
|---|---|
| Replace Transaction pair FK with global-ID-only FK | Cross-ledger parent INSERT/UPDATE accepted by the mutant; structural tests fail. |
| Replace Category pair FK with global-ID-only FK | Independent foreign-category INSERT/UPDATE tests fail. |
| Remove canonical uniqueness | Duplicate-category direct SQL regression fails. |
| Weaken positive/finite amount CHECK or bypass mapped amount binder | Zero/NaN or pre-driver float/excess-scale regressions fail at the claimed boundary. |
| Bypass exact-sum acceptance guards | Under/over-allocation succeeds or mutates state; the financial regression fails. Mutate all redundant guards needed to introduce the claimed defect. |
| Validate using a parent amount read before acquiring its lock | Gated amount-change waiter test detects stale validation; timing alone cannot satisfy it. |
| Drop category SHARE protection or permit inactive/wrong-direction selection | Deactivation race or explicit eligibility regression fails. |
| Accept an incompatible selected fallback or default_unclassified source on an ordinary category | Fallback identity/provenance regression fails without creating or repairing any row. |
| Fill a short set automatically | Exact-input/Unclassified-policy regression fails; this design has no automatic remainder code to remove. |
| Remove scoped parent/category predicates | Missing-versus-foreign and unchanged-state service tests fail; a later FK error is not the expected private not-found contract. |
| Commit inside the primitive | Outer-rollback/composition regression fails. |
| Weaken real private caller boundary or use raw pytest payload parameters | Artifact/callspec scanner detects actual disclosure. |

Each control must reach the intended regression, not a setup/import/timeout error.
Mutate disposable processes/databases or exact temporary source patches; restore
source byte-for-byte and schema inventories in finally, then pass the original
target again. Retain no weak-mode flag, alternate implementation or production
probe. No predecessor correction is smuggled into these allocation-specific tests.

## 14. Documentation and acceptance limits

During later approved implementation, a narrow ADR should record the allocation
zero-row tightening, concrete source spelling, pair-key extensions, exact-input
policy, retention/locking rules and caller-owned transaction contract. Update V1's
allocation CHECK only with approval; do not erase its provenance fields or rewrite
accepted predecessor financial semantics. Extend the short transaction author guide
with composition, scoped queries, exact-set and privacy/cleanup obligations.

Migration acceptance uses an independently owned database at exact 0004 with
populated predecessor data, including Transactions, inactive categories and optional
Cash/cards. Upgrade preserves complete rows/inventory and creates zero allocations.
Populate allocations; downgrade/re-upgrade removes/recreates only owned objects and
preserves all predecessor data. Historical named-revision tests remain intact.
No test may downgrade the shared session fixture out from under another test.

Record only sanitized commands, counts, outcome/constraint summaries, actual
limitations and restoration evidence. PEI-014 fixtures and this internal primitive
do not prove request authorization or SQL scoping for transaction endpoints that
do not exist yet. PEI-024 still owes its own raw-input boundary, fresh authorization,
aggregate save/rollback/commit behavior, read consistency, role matrix, A/B resource
HTTP tests and sensitivity controls. PEI-025 and all extraction/item/relation/report
work remain outside this ticket. No implementation test has run for this design.

## 15. Decisions requiring approval

Direct ledger ownership, UUID identity, NUMERIC(19,4), the ten V1 columns, exact
balance and schema/service-only sequencing already have authority. The remaining
choices are:

1. **Canonical zero and uniqueness:** positive allocation rows, empty set for a
   zero Transaction, and one row per ledger/transaction/category. Approve the
   explicit tightening of allocation amount >=0 to >0; reject zero/duplicate input
   rather than silently dropping or merging it. Reuse TransactionAmount unchanged.
2. **Provenance clarification:** resolve the conflicting source spelling in favor
   of V1's default_unclassified; require exact Decimal [0,1] confidence or NULL,
   and explicit source/confirmation input. No allocation creator
   field or audit-history promise. Record the source-spelling resolution in an ADR.
3. **Relational extension and migration:** two parent pair unique indexes, both
   composite FKs plus direct Ledger FK, NO ACTION throughout, canonical unique and
   category lookup indexes, and additive 20261006_0005 after 20261006_0004. No
   backfill; destructive allocation downgrade preserves every predecessor object
   except the two explicitly added pair indexes.
4. **Balancing policy:** complete exact caller-supplied sets, including explicit
   Unclassified, with no automatic remainder/default/repair. Use parent-lock service
   validation instead of aggregate triggers/totals; acknowledge privileged-SQL and
   initially unallocated predecessor-row limitations.
5. **Write interface and replacement:** editor-minimum LedgerAccess plus an active
   non-autocommit PostgreSQL Connection owned by the caller; no committing wrapper.
   Apply a whole-set diff preserving retained UUIDs and no-op timestamps, return a
   provisional result ordered by category UUID, and defer a standalone reader to
   PEI-024. Caller must roll back on failure and publish only after one confirmed commit.
6. **Eligibility/concurrency:** direction-compatible categories, active for new or
   changed rows, with unchanged full-row retention for inactive historical references.
   Transaction FOR UPDATE followed by UUID-ordered Category FOR SHARE, READ COMMITTED,
   bounded waits, and last successful serialized replacement wins. No ledger-wide
   lock, optimistic versioning or automatic retry.
7. **Kinds and status:** apply exact balancing/scope rules to transfer and adjustment
   as well as ordinary inflows/outflows; refunds/reimbursements classify their own
   inflow, without relation propagation. Keep the primitive status-neutral and
   preserve allocations on void; PEI-024 must decide user-facing voided-edit policy.

Approval of this design would authorize planning only. No transaction/allocation
HTTP API, UI, extraction, itemization, relations, reporting or PEI-024+ implementation
is included.

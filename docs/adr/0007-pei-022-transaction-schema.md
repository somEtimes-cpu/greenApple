# ADR-0007 — Ledger-owned transaction facts

Status: Accepted design; implementation subject to independent review
Date: 2026-10-06

## Context

PEI-022 approval resolves DESIGN §11.2's proposed user ownership against the
concrete V1 schema and SECURITY's direct ledger-ownership boundary. The eventual
V1 schema also names Merchant and TransactionProposal FKs whose target tables
are not implemented. This ticket establishes persistence, not a posting API.

## Decision

Use exactly the approved sixteen Transaction columns. ledger_id owns the fact;
created_by_user_id is creator provenance, never authorization or a membership FK.
Removing creator membership preserves history; deleting a referenced creator is
restricted. Stage merchant_id and created_from_proposal_id until their owning
tables exist; their future requirements are retained, not discarded.

Store a non-negative finite magnitude in NUMERIC(19,4), including zero. This
clarifies DESIGN §55.1's “positive” wording using V1 §6.13, DESIGN §32 and AGENTS.
Zero is known money, not missing money. Direction determines flow. The inclusive
upper bound is 999999999999999.9999; the finite upper CHECK also rejects PostgreSQL
NaN. No float conversion, currency-specific rounding or financial arithmetic is
introduced.

TransactionAmount protects supported SQLAlchemy ORM/Core typed writes: Decimal
only, finite, bounded, exactly representable at four places, independent of the
ambient Decimal context. Redundant trailing zeros are permitted; negative zero
becomes unsigned four-place zero. int, bool, float, strings and lossy excess scale
are rejected before driver INSERT. SQL NULL reaches NOT NULL enforcement.
Raw SQL bypasses this binding guard: PostgreSQL NUMERIC rounds before CHECK,
including tiny negative values rounded to stored zero. It cannot reconstruct
original input. Raw trusted SQL remains a separate, narrower stored-value boundary.

Use non-native constrained VARCHAR enums with lowercase values. Both confirmed
and voided rows obey this matrix:

| Kind | Inflow | Outflow |
|---|---|---|
| purchase | rejected | allowed |
| income | allowed | rejected |
| refund | allowed | rejected |
| reimbursement | allowed | rejected |
| transfer | allowed | allowed |
| adjustment | allowed | allowed |

Refund and reimbursement remain distinct. No kind inference, negative encoding,
second transfer leg, pairing or claim/relation semantics are added. Future totals
exclude voided records and transfers according to the product specification.
Voiding retains the fact; later operations explicitly update status/updated_at.
This schema does not make other columns immutable or expose a void operation.

currency is required CHAR(3), with a portable stored-shape CHECK for three ASCII
uppercase letters. This is neither ISO catalog membership nor wire-input fidelity:
PostgreSQL pads CHAR, discards excess trailing spaces and truncates explicit casts.
No base-currency equality, fallback or FX conversion is added. PEI-024 must validate
original input and the currency catalog before database casting.

occurred_on is the required business DATE; occurred_at is an optional precise
TIMESTAMPTZ. The business date need not equal the UTC instant's date. Do not invent
midnight or recompute historical dates from later ledger timezone changes.
created_at/updated_at default to row-time now(), not occurrence. No update trigger.
Nullable descriptors are nonblank ordinary-space-trimmed text, bounded to 255;
nullable notes remain nonblank TEXT without a new schema cap. Both counterparty
fields may coexist or be unknown. DB checks are not complete Unicode sanitation
or universal secret detection.

An optional payment reference uses an immediate, nondeferrable MATCH SIMPLE
composite FK (ledger_id, payment_method_id), NO ACTION on update/delete. Add the
nonpartial parent unique index ux_payment_methods_ledger_id_id; existing payment
indexes remain unchanged. Referenced parent delete/rekey/ledger move cannot erase
or reassign history. Inactive card/Cash references remain valid, and existing API
deactivation/reactivation preserves transaction rows. Cash is still optional,
including zero Cash rows. There is no active-selection check or provisioning.

Only the ledger/date/UUID descending lookup index and ledger/payment lookup index
are added to transactions. Revision 20261006_0004 follows 20261005_0003; upgrade
creates an empty table without backfill or predecessor rewrites. Downgrade removes
transaction data/table-owned objects and the new parent pair index only, preserving
exact predecessor schema/data. It is destructive test/forward-correction tooling,
not recommended production rollback after financial history exists.

## Consequences

PostgreSQL is authoritative for numeric coercion, timestamps, FK races, schema
inventory and migration preservation. SQLite checks portability and declared
timezone metadata only. Structural same-ledger integrity is not membership
authorization or isolation proof for future APIs. PEI-023 allocations, PEI-024
validation/authorization/CRUD and later resources must establish their own proofs.
No transaction service/DTO/route, UI, category FK, relation or placeholder table.

## Alternatives considered

Reject floating-point writes and raw-NUMERIC-only guarantees: they cannot preserve
exact supported Decimal input. Reject native PostgreSQL enums and regex-only
currency checks to keep migrations portable. Reject global payment-ID-only FKs
because existing foreign-ledger UUIDs would be structurally accepted. Reject
membership-based creator FKs and cascading history deletion. Do not instantiate
future tables merely to satisfy conceptual-schema references ahead of their tickets.

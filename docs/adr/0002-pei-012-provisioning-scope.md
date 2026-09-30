# ADR 0002 — PEI-012 provisioning scope

Status: accepted by the user, 2026-09-30.

PEI-012 introduces only the category table, fixed manifest, and internal seeding
needed for atomic `/me` provisioning, ahead of PEI-020. Category APIs, UI,
deactivation, targets and ledger authorization dependencies remain out of scope.

SECURITY.md §20 requires recording login provisioning; the persistent audit table
in V1_ENGINEERING_SPEC.md §6.26 is explicitly deferred. Privacy-safe diagnostics
are emitted only after confirmed commit. They are not durable auditing: a crash
between commit and logging can omit an event, and an unconfirmed COMMIT cannot
be logged as confirmed creation. No audit table or outbox is introduced.

Existing membership prevents automatic Personal-ledger creation in PEI-012/V1.
Future invitation/sharing may need explicit personal-ledger identification;
no identity-schema marker or inferred orphan ownership is added now.

See the [approved design](../superpowers/specs/2026-09-30-pei-012-me-provisioning-design.md)
and [implementation plan](../superpowers/plans/2026-09-30-pei-012-me-provisioning.md).

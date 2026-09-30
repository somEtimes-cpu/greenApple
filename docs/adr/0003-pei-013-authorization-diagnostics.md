# ADR 0003 — PEI-013 authorization diagnostics

Status: Accepted by the user, 2026-09-30.

## Context

SECURITY.md §20 requires summarized failed-authorization records.
V1_ENGINEERING_SPEC.md §6.26 describes persistent audit events. ADR 0002 deferred
that table for PEI-012; its approval did not automatically extend to PEI-013.

## Decision

For PEI-013, record denied/failed ledger authorization through privacy-safe
structured diagnostics: fixed event/outcome codes, a server-generated request ID,
and duration. Do not record credentials, identity/profile data, raw target IDs,
request contents, SQL parameters, or exception representations.

No persistent audit-event table, migration, or outbox is introduced. This is a
narrow, separately approved PEI-013 deferral, not a removal of future auditability
requirements or authorization for later-ticket work.

## Consequences

These diagnostics are not durable auditing. A process crash or logging failure
can lose a record. Logging failure cannot grant access. Database membership and
minimum-role checks remain authoritative and fail closed independently of logs.

See the [approved design](../superpowers/specs/2026-09-30-pei-013-ledger-authorization-design.md)
and [implementation plan](../superpowers/plans/2026-09-30-pei-013-ledger-authorization.md).
This ADR records approval; it does not authorize implementation.

# ADR-0006 — Ledger-scoped payment metadata

Status: Accepted
Date: 2026-10-05

## Context

DESIGN §19.2 suggested user ownership; the concrete V1 schema and SECURITY
require direct ledger ownership for tenant resources. PEI-021 approval explicitly
resolves that discrepancy without changing membership authorization.

## Decision

Use ledger_id only, with a non-cascading FK and no direct user ownership. Cash
and card are the only initial types. Cash is an optional singleton including
inactive rows; zero is valid. Only authorized POST creates methods: no provisioning,
read-time initialization, migration backfill or repair. Cash can be renamed,
deactivated and reactivated; it is not required, default or system-protected.

Type and last_four are immutable. Cards require four ASCII digits, never a suffix
extracted from a longer number. Descriptors are nullable, trimmed and bounded.
Duplicate card metadata is legal and never establishes identity or cleanup rights.
Always deactivate rather than hard-delete via the API. Historical displays use
current metadata, not versioned labels.

The finite contract excludes PAN/CVV fields and rejects specified PAN-like inputs,
including twelve combined Unicode decimal digits across descriptors. It is not
universal DLP, PCI certification, or a claim that arbitrary text cannot encode secrets.

## Consequences

One additive migration creates an empty table. Downgrade to the predecessor drops
payment metadata and its owned objects only; this destructive operation is test/
forward-correction tooling, not recommended production rollback after data exists.
Transactions, selection/defaults, broader types and frontend management remain deferred.

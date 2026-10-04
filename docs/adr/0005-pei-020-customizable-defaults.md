# ADR-0005 — PEI-020 customizable category defaults

Status: Accepted
Date: 2026-10-04

## Context

The category API permits renaming and deactivating ordinary defaults. PEI-012's
full-manifest recovery/check policy would undo or reject that customization.
The approved PEI-020 design amends only category work within accepted graphs.

## Decision

Keep the existing user lock, membership enumeration, structural validation,
membership counts, explicit private/shared/multiple-owner branches and non-owner
skip. Graph classification precedes category work and cannot depend on category
contents. No memberships still means atomic Personal/owner creation and the full
21-row seed, including existing-user completion. Never adopt an orphan ledger.

For an established accepted owner ledger, check only its case-insensitive
Unclassified fallback: system, active, direction `both`. Missing/incompatible
fallback is a conflict, never repaired; metadata refresh rolls back as well.
Ordinary defaults may be renamed, removed or deactivated without restoration or
rejection. Non-owner memberships still receive no category check or seed.

Keep the full seeder and full-manifest checker unchanged for their original
internal contracts; derive the reduced fallback from that same manifest.

## Consequences

Repeat `/me` preserves category customization and remains `existing`. The old
established-private category recovery case now conflicts if the fallback is
absent. This does not change any topology or ownership policy, and historical
PEI-012 validation evidence is not rewritten.

## Alternatives considered

Restoring ordinary defaults or requiring the entire manifest would contradict
editable categories. Repairing an established fallback would broaden provisioning
authority; accepting its absence would remove the required classification sink.

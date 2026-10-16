# ADR-0010 PEI-025 coordination and review policy

Status: Accepted user process decision, relayed by the sole lead  
Date: 2026-10-16

## Context

PEI-025 documents retain CONTROL handoffs and mandatory human keyboard-only and
VoiceOver sign-offs. The lead's reconciliation assignment explicitly supersedes
that process. Repository instructions require an explicit record when contracts
conflict; the ADR convention includes material engineering-contract changes.
The visual application candidate remains
`459eb1292c09dd8dc9752ac492ab3d82ad4c0765`, based on
`4b5de7923255045aaa2dbb2531bbf931feded79e`.

## Decision

- Sole lead chat `01a13e4a-fc89-71e0-baa8-2a068e0a84ff` owns design, orchestration
  and worker assignments. Chat `01a1430f-f327-7223-8f64-a2395123f552` is the Dell
  implementation worker. CONTROL/controller no longer approves or assigns work.
- Retire standalone mandatory human keyboard-only and VoiceOver sign-offs.
  Preserve product labels, keyboard operation, focus, announcements, automated
  accessibility regressions, and all financial/security/privacy requirements.
- Record human functional acceptance separately as **NOT RUN**. Automated passes
  and retired sign-offs establish neither accessibility certification nor ticket
  acceptance. Historical results remain evidence for their recorded revisions.
- Use the approved October 16 neutral/pastel direction wherever it differs from
  Folio or older visual exclusions. This changes no financial behavior or schema.

## Consequences

Current disposition notices supersede conflicting CONTROL/manual-gate wording
without rewriting historical evidence. Optional human observations require a
separate assignment and an honest record of what was observed. No tests, builds
or runtime are rerun for this documentation-only reconciliation.

Mac R2.1 remains **CLOSED BLOCKED**. Merge, push, deployment and deletion require
separate human approval; this decision authorizes none of them.

## Alternatives considered

Keeping CONTROL or mandatory manual sign-offs conflicts with the lead's explicit
policy override. Removing keyboard behavior or automated accessibility coverage
would weaken product requirements and is outside that override.

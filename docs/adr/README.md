# Architecture Decision Records

Use ADRs for decisions that materially change the product or engineering contract.

## Accepted records

- [0007 — PEI-022 ledger-owned transaction facts](0007-pei-022-transaction-schema.md)
- [0006 — PEI-021 ledger payment metadata](0006-pei-021-ledger-payment-methods.md)

- [0005 — PEI-020 customizable category defaults](0005-pei-020-customizable-defaults.md)
- [0004 — PEI-015 browser session storage](0004-pei-015-browser-session-storage.md)

Suggested initial records:

- ADR-001 Evidence is independent from transactions
- ADR-002 Transactions use allocations instead of one category
- ADR-003 Itemization is optional enrichment
- ADR-004 Reimbursements use claim groups
- ADR-005 Small models extract; large model interprets
- ADR-006 Application code orchestrates and validates
- ADR-007 Personal preferences are explicit persisted context
- ADR-008 Large original uploads are ephemeral after derivative verification
- ADR-009 Bank integration is reconciliation, not foundation
- ADR-010 Cash flow and adjusted personal spending are separate report concepts
- ADR-011 Authentication uses external OIDC/JWT identity
- ADR-012 Authorization is ledger-membership based
- ADR-013 Private XPS deployment uses Tailscale before public cloud exposure

## Template

```markdown
# ADR-NNN Title

Status: Proposed | Accepted | Superseded
Date: YYYY-MM-DD

## Context

## Decision

## Consequences

## Alternatives considered
```

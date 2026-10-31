# PEI-071–073 reimbursements (backend, FULL tier)

- Authority: DESIGN §21, V1 §6.13/6.19–21, supervisor's explicit bundle rules.
- Scope: new models/exports/migration, reimbursement contracts/service/HTTP,
  transaction edit/void hooks, shared audit helper, router, tests and ticket status.
- No transaction creation requirement, kind rewrite, refund matching or frontend.
- Migration 20261101_0022 expands 0020 with groups, expenses and payments only;
  direct ledger IDs, same-ledger composite FKs, creator FK, indexed memberships,
  status/claim-status and money CHECKs, CHAR(3), exact NUMERIC(19,4) bindings.
- Supervisor clarification tightens V1 payment CHECK >=0 to >0 and adds creator
  and direct member ledger IDs; these preserve product semantics, no ADR needed.
- Reads: viewer; writes: editor; real ledger auth precedes body/query parsing.
  Scoped missing/foreign groups and transactions return indistinguishable 404s.
- Existing transaction/audit commit boundary is reused; audit contains IDs only.
  Factor audit insertion into a shared helper; keep transaction callers compatible.
- Lock current membership, then transaction, then group; multi-group void locks
  100 groups per batch in UUID order. Group-only writes never lock transactions.
  Under READ COMMITTED, transaction locks serialize cross-group sum validation;
  group locks serialize membership, status, deletion and total recomputation.
- Expense: confirmed outflow, matching currency, 0 <= reimbursable <= amount;
  default full amount/planned. All noncancelled group claims count toward its cap,
  including personal/rejected; those two are excluded only from default submission.
- Payment: confirmed inflow, matching currency, 0 < applied <= amount; active
  noncancelled group applications share the transaction cap. Non-reimbursement
  kind yields kind_warning (also top-level on PUT); financial fields stay untouched.
- PUT is an idempotent replacement/upsert; omitted expense fields use defaults.
  DELETE detaches; missing member is 404. Group DELETE requires no retained members.
- submitted_amount snapshots eligible active expenses on initial submission unless
  supplied. Approved amount, when non-null, overrides submitted as the target.
  Repeating submitted on an in-flight claim updates targets (omitted values stay).

| Current | User action / derived event | Result |
| --- | --- | --- |
| open | submitted | snapshot target, then derive from payments |
| submitted/partially_reimbursed/reimbursed | submitted | update targets, derive |
| open or in-flight | closed / cancelled | chosen terminal state |
| in-flight | payment attach/update/detach/void | paid >= target: reimbursed; otherwise zero paid: submitted; otherwise partially_reimbursed |
| open | payment change | remain open, update totals |
| closed/cancelled | payment change | retain terminal state, update totals |
| any | other status transition | 409 (identical terminal/open is idempotent) |

- Reject stored aggregate overflow; group currency edits require open/no members.
  Zero target with zero paid derives reimbursed; overpayment has negative difference.
  closed_at is set only for closed. Terminal groups cannot reopen; members can be
  corrected/detached, but cancelled groups reject PUT. Closed may retain a difference.
- reimbursed_amount always recomputes from confirmed payments in the same write;
  client reimbursed_amount is ignored. expense_total sums confirmed memberships;
  difference is target - paid, null before submission without an approved target.
- Voiding retains members, excludes their values, recomputes all affected groups;
  any retained membership blocks amount/direction/currency edits (409), unlink first.
- List: status filter, UUID keyset cursor, limit 1–100 (default 50), ledger-scoped.
  Detail: member_limit 1–100 and independent expense_cursor/payment_cursor;
  next_expense_cursor/next_payment_cursor, counterpart summaries and active flags.
- Rollout: expand, upgrade all transaction writers, then enable reimbursement use.
  Old writers lack guards/recompute: disable writes during mixed-version rollout.
  Rollback retains schema and disables all member transaction mutations. Explicit
  downgrade drops only new tables/claims, for disposable DB or approved backup restore.
- Proof: strict money/lifecycle, every-route tenancy/roles, audit atomicity, PG lock
  races, populated PG/SQLite up/down, unchanged transaction contracts, full backend.

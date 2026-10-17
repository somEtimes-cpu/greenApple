# ADR-0011 — PEI-028 target-only staging

Status: ACCEPTED written design and human-approved implementation plan;
execution beginning with T1 independent-test preparation — not implemented or validated
Date: 2026-10-16

## Context

DESIGN §§22–23/42 distinguishes cash flow from adjusted personal spending and
eventually shows monthly reference target, actual personal spending and difference.
V1 §§6.5/22–23 specifies a ledger/month/currency reference and eventual report
target/difference with linked refund/reimbursement adjustments. PEI-027 implements
basic gross cash flow, not adjusted personal cost. Using its outflows as actual
personal spending would misstate those requirements, especially across months.

Historical drafting boundary: the human chose to wait before comparisons. After the lead explained that linked
refunds/reimbursements determine personal cost, the human explicitly said
“Okk sure continue”. This authorized drafting the reference-only design for
written review, not implementation, an implementation plan or acceptance of all
technical contracts. Source inspected: d90e59ab5b9d84f772d9d54bcc12d0ddb5e87fa5.
No monthly-target model/service/API currently exists.

Independent Sol/high review of `d90e59a..cee1024` found no actionable findings.
After reviewing the written design and discussing late/multi-month reimbursement
and the remaining partial/advance handling gaps, the human said “Ok this may be
a future problem. Let’s keep going and discuss it when problem aroses”. This
accepts the target-only written design for planning, not implementation or those
future comparison rules. The human subsequently explicitly said “Approved” to the
[written plan](../superpowers/plans/2026-10-16-pei-028-monthly-targets.md) at
`74a660b451eedaf12c2c6df1ee13b2ccf161f117`. Execution begins with T1 independent-test
preparation; no task or validation is complete. The original
draft-stage/proposed wording below is retained as decision history; partial and
advance rules require their own future design before comparisons.

## Decision

Propose PEI-028 as storage and management of an optional monthly reference only.
Do not show target-versus-actual, difference, remaining amount, progress/scoring
or zero-valued comparison placeholders until adjusted personal spending is
implemented and its comparison design reviewed. This stages the existing eventual
requirements; it does not redefine personal spending, remove linked-adjustment
requirements or claim full V1 reporting complete. The existing cash-flow API and
schema stay unchanged. No unaccepted Decision-1 proposal is incorporated.

Use a dedicated `/targets` view with existing authenticated shell, navigation,
nonce/CSP protection and public workspace scope port. Keep its writes/draft
lifecycle separate from the read-only Reports controller. Preserve the approved
neutral/pastel direction and mobile/desktop/accessibility requirements.

Proposed resource: one optional direct-ledger-owned reference per calendar month
and currency, exact non-negative Decimal/NUMERIC(19,4), including genuine zero;
absence and unavailable reads remain distinct. No FX, carry-forward or category
targets. Month/currency are immutable; notes, if retained as proposed, are bounded
500-code-point private text. Viewer reads; owner/editor writes, matching financial
reference permissions rather than owner-only ledger administration. A small
selected-pair GET/create/PATCH/explicit-clear API, named uniqueness constraint and
normal scoped row locks suffice. No versioning/idempotency/retry framework.

Explicit user clear removes only the reference row, never transactions or other
financial facts. Payload-free business audit create/change/clear events share
its commit, retaining only the existing producer shape/required authority and
resource IDs, not target values, notes, month or currency. This is not a value
history or diagnostic logging exception. One future additive Alembic migration
must preserve predecessor data; destructive migrations/agent cleanup are not
authorized by a supported user clear. Downgrade remains disposable-test/forward-
correction tooling, not a production rollback recommendation.

Use private in-memory state with synchronous privacy purge and request ownership;
no target values/selection IDs in navigation/history/storage/logs/telemetry/captures.
Only the authenticated API wire and narrowly required internal audit IDs carry
their necessary data. An uncertain mutation is not retried automatically: read
back, review and reconfirm explicitly. Last-committed-write semantics and limits
must be visible rather than disguised as optimistic conflict detection.

Exact proposed contracts and later validation criteria are in the
[written design](../superpowers/specs/2026-10-16-pei-028-monthly-targets-design.md).
Fresh independent design review and human written approval preceded the linked
plan; the human has now explicitly approved it and execution begins with T1
independent-test preparation. This approval/bootstrap update runs no
migration/code/test/runtime and does not establish functional acceptance.

## Consequences

References can be saved independently of incomplete spending/linkage domains.
The extra route keeps dirty/uncertain writes out of reports but requires narrowly
scoped navigation/provider/CSP integration and its regression coverage. Delayed
comparisons are intentionally unavailable, not fabricated as zero. Last-writer
behavior can overwrite another tab's supplied fields; no versioning claim is
made. Explicit clear loses reference content; audit intentionally cannot restore
amounts/notes. Arbitrary private notes are not universally secret-safe/DLP-certified.

Existing auth/ledger/financial drafts and PEI-027 remain unchanged. Mac runtime
hold, monitor PAUSED and human functional acceptance NOT RUN remain. No Go,
performance project, later-ticket implementation, dependency/infrastructure,
merge/PR/deployment/exposure/deletion/cleanup permission follows from this ADR.

## Alternatives considered

- Compare targets with cash-flow outflows now: rejected; not adjusted personal
  spending and contrary to the human's comparison deferral.
- Edit inline on Reports: fewer navigation steps, but couples writes and private
  drafts to read-only reporting. Dedicated view is the proposed default.
- Defer all target storage: simplest interim state, but omits the useful
  reference-only stage the human authorized designing.
- Implement adjusted-spending/linkage first or add generic versioning/event
  infrastructure: expands beyond this ticket's authorized written scope.

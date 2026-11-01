# PEI-080/081: cash flow and adjusted personal spending

Scope: backend only; DESIGN §§20–22,24 and engineering §§22–23.
Plan: shared exact SQL formulas → scoped readers/contracts/routes → financial,
authorization and bounded-read tests → independent review and full validation.
No schema, writer, dependency, or stored-data changes. ADR-0029's read-time
aggregation applies. Existing monthly API and its callers remain compatible.
Forward path: deploy additive endpoints; rollback: remove them, no backfill.

## Dates, ownership and bounds
Viewer+ membership is required before parsing; unrelated ledgers return 404.
Both dates are required ISO calendar dates, inclusive, ordered, spanning at most
24 calendar months. `occurred_on` is the stored ledger-local business date;
never reinterpret it using UTC `occurred_at` or a subsequently changed timezone.
Every source/join is ledger-scoped. Reads share one read-only repeatable-read
snapshot, existing 10s statement/5s lock timeouts, and aggregate in PostgreSQL.
Only confirmed transactions contribute. Each currency has independent totals.
Return at most 200 adjustment records, ordered deterministically, with `truncated`;
the cap never changes totals. Original transaction ids remain in adjustment rows.

## Exact formulas
Cash flow: I = sum(non-transfer inflows); O = sum(non-transfer outflows);
N = I − O. Transfers are separate sums T_in/T_out. Refund/reimbursement inflows
use their own date. Return totals and a month series (including empty months).
Personal spending: G_c = sum(qualifying original outflow allocations in category c);
F_c = sum(attributed active refund_of amounts); R_c = sum(attributed reimbursements);
P_c = G_c − F_c − R_c. Totals sum categories; Unclassified remains a category.
Inflow allocations never enter personal spending, including income/refunds/payments.

Largest remainder LR(A, weights): express Decimal/NUMERIC amounts in 0.0001 units.
For each positive weight w_i, compute exact integer quotient q_i and remainder r_i
of A_units * w_i_units divided by sum(w_units). Add one unit to the first
A_units − sum(q_i) rows ordered by r_i descending, then UUID ascending.
Thus sum(LR) = A exactly; no binary floating point or rounded division is used.
Refund relation f contributes LR(f.amount, original allocation amounts), using
allocation UUID for ties. Source/target must be active, non-transfer, same-currency.
For each non-cancelled group touching original expenses in the requested range:
B = sum(active non-transfer payment applied_amount), the source of reimbursed_amount;
W = sum(active non-personal/non-rejected non-transfer expense reimbursable_amount).
D = min(B,W); U = B − D. Distribute D over ALL eligible group expenses, including
those outside the requested range, with expense transaction UUID for ties;
then split each share across its original allocations using LR again.
Shares never exceed reimbursable amounts. Zero weights receive zero.
U is `unattributed_reimbursement`, once per relevant group/currency, even if W=0.
It is a group diagnostic, not a date-booked amount; overlapping group reports must
not sum U. Personal/rejected/voided/transfer members receive no reimbursement share.
Refund adjustments expose relation/source ids and source date. Reimbursement
adjustments expose group/original ids and `counterpart_date` = latest active payment
date (group attribution is pooled, not an invented payment-to-expense match).
Combined refund + reimbursement credits can exceed gross: preserve the signed net
and expose `over_adjusted`, never silently clamp or erase a legitimate adjustment.

## Proof and validation
LR(0.0002; 1,1,1) = (0.0001,0.0001,0), ties in UUID order.
LR(10; 10,20,30) = (1.6667,3.3333,5), summing exactly to 10.
August travel 440.59, paid September 440.59: August G=R=440.59,P=0;
September cash I=440.59, while September personal spending receives no inflow.
Test formulas, multi-period groups, overpayments, combined credits, voids, transfers,
0.0001 precision, tenant roles/404s, SQL scoping, caps, ranges and snapshot safety.

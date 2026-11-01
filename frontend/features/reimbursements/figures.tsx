import { Money } from "../../components/ui/money";
import type { GroupDetail, GroupSummary } from "./contracts";

export function ClaimFigures({
  group,
  detailed = false,
}: {
  group: GroupSummary | GroupDetail;
  detailed?: boolean;
}) {
  const figures: [string, string | null][] = [];
  if (detailed && "expense_total" in group) figures.push(["Expense total", group.expense_total]);
  figures.push(["Submitted", group.submitted_amount]);
  if (detailed && group.approved_amount !== null) figures.push(["Approved", group.approved_amount]);
  figures.push(["Reimbursed", group.reimbursed_amount], ["Difference", group.difference]);
  return (
    <dl className="claim-figures">
      {figures.map(([label, amount]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>
            {amount === null ? <span>—</span> : <Money amount={amount} currency={group.currency} />}
          </dd>
        </div>
      ))}
    </dl>
  );
}

import { TransactionForm } from "../../../features/transactions/transaction-form";
import { TransactionHeading } from "../../../features/transactions/page-heading";
import { DescribeIt } from "../../../features/proposals/describe-it";
export const dynamic = "force-dynamic";
export default function NewPage() {
  return (
    <>
      <TransactionHeading id="new-transaction-heading">New transaction</TransactionHeading>
      <DescribeIt />
      <TransactionForm />
    </>
  );
}

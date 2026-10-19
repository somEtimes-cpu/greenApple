import { TransactionForm } from "../../../features/transactions/transaction-form";
import { TransactionHeading } from "../../../features/transactions/page-heading";
export const dynamic = "force-dynamic";
export default function NewPage() {
  return (
    <>
      <TransactionHeading>New transaction</TransactionHeading>
      <TransactionForm />
    </>
  );
}

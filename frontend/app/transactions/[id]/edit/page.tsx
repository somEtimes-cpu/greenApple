import { TransactionForm } from "../../../../features/transactions/transaction-form";
import { TransactionHeading } from "../../../../features/transactions/page-heading";
import { UUIDSchema } from "../../../../features/transactions/contracts";
export const dynamic = "force-dynamic";
export default async function EditPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return UUIDSchema.safeParse(id).success ? (
    <>
      <TransactionHeading>Edit transaction</TransactionHeading>
      <TransactionForm transactionId={id} />
    </>
  ) : (
    <p>Transaction unavailable.</p>
  );
}

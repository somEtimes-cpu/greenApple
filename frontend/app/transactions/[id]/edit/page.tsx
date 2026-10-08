import { TransactionForm } from "../../../../features/transactions/transaction-form";
import { UUIDSchema } from "../../../../features/transactions/contracts";
export const dynamic = "force-dynamic";
export default async function EditPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return UUIDSchema.safeParse(id).success ? <><h1 tabIndex={-1}>Edit transaction</h1><TransactionForm transactionId={id} /></> : <p>Transaction unavailable.</p>;
}

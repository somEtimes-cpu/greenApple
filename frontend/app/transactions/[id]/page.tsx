import { TransactionDetailView } from "../../../features/transactions/detail";
import { UUIDSchema } from "../../../features/transactions/contracts";
export const dynamic = "force-dynamic";
export default async function DetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return UUIDSchema.safeParse(id).success ? (
    <TransactionDetailView transactionId={id} />
  ) : (
    <p>Transaction unavailable.</p>
  );
}

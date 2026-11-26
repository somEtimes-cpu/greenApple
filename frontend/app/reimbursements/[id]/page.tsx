import { ClaimDetail } from "../../../features/reimbursements/detail";
import { UUIDSchema } from "../../../features/transactions/contracts";
export const dynamic = "force-dynamic";
export default async function ClaimPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return UUIDSchema.safeParse(id).success ? (
    <ClaimDetail key={id} id={id} />
  ) : (
    <p>This claim isn’t available.</p>
  );
}

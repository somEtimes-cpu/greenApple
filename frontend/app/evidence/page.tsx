import { EvidenceView } from "../../features/evidence/evidence-view";
import { UUIDSchema } from "../../features/transactions/contracts";

export default async function EvidencePage({
  searchParams,
}: {
  searchParams: Promise<{ review?: string | string[] }>;
}) {
  const requested = UUIDSchema.safeParse((await searchParams).review);
  return <EvidenceView reviewBundleId={requested.success ? requested.data : undefined} />;
}

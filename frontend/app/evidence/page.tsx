import { EvidenceView } from "../../features/evidence/evidence-view";
import { UUIDSchema } from "../../features/transactions/contracts";
import { EvidenceStateFilterSchema } from "../../features/evidence/contracts";

export default async function EvidencePage({
  searchParams,
}: {
  searchParams: Promise<{ review?: string | string[]; state?: string | string[] }>;
}) {
  const params = await searchParams;
  const requested = UUIDSchema.safeParse(params.review);
  const filter = EvidenceStateFilterSchema.safeParse(params.state);
  return (
    <EvidenceView
      reviewBundleId={requested.success ? requested.data : undefined}
      initialFilter={filter.success ? filter.data : "all"}
    />
  );
}

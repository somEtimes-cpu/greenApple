import type { EvidenceSummary } from "../evidence/contracts";
import { NavigationLink } from "../../components/ui/navigation";
import { ReceiptTrack } from "./receipt-track";

const stages = ["Reading", "Understanding", "Ready"] as const;

export function receiptStage(bundle: Pick<EvidenceSummary, "status" | "pending_proposal_id">) {
  switch (bundle.status) {
    case "queued":
    case "preprocessing":
    case "extracting":
      return 1;
    case "interpreting":
      return 2;
    case "review_required":
      return bundle.pending_proposal_id ? 3 : null;
    default:
      return null;
  }
}

export function ReceiptCard({ bundle }: { bundle: EvidenceSummary }) {
  const stage = receiptStage(bundle);
  if (stage === null && !bundle.pending_proposal_id) return null;
  return (
    <article className="today-receipt" aria-label={bundle.title || "Receipt bundle"}>
      <div className="today-receipt-heading">
        <h3>{bundle.title || "Receipt bundle"}</h3>
        <span>
          {bundle.status === "failed"
            ? "Failed"
            : stage === 3 || stage === null
              ? "Needs review"
              : "Processing"}
        </span>
      </div>
      <div
        className="today-track"
        data-stage={stage ?? 0}
        role="img"
        aria-label={
          stage === null
            ? "Processing stage unavailable"
            : stage === 3
              ? "Ready to review"
              : `${stages[stage - 1]} the receipt`
        }
      >
        <ReceiptTrack bundleId={bundle.id} stage={stage ?? 0} />
        <ol aria-hidden="true">
          {stages.map((name, index) => (
            <li key={name} data-complete={stage !== null && stage > index}>
              {name}
            </li>
          ))}
        </ol>
      </div>
      {bundle.pending_proposal_id && (
        <NavigationLink
          activePath="/"
          className="ui-button ui-button-primary"
          href={`/evidence?review=${bundle.id}`}
        >
          Review
        </NavigationLink>
      )}
    </article>
  );
}

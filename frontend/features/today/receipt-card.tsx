import type { EvidenceSummary } from "../evidence/contracts";
import { NavigationLink } from "../../components/ui/navigation";
import { ReceiptStages, receiptStage } from "../evidence/receipt-track";
export { receiptStage } from "../evidence/receipt-track";

export function ReceiptCard({ bundle }: { bundle: EvidenceSummary }) {
  const stage = receiptStage(bundle);
  if (stage === null && !bundle.pending_proposal_id) return null;
  return (
    <article className="today-receipt" aria-label={bundle.title || "Untitled receipt"}>
      <div className="today-receipt-heading">
        <h3>{bundle.title || "Untitled receipt"}</h3>
        <span className="mono-label">
          {bundle.status === "failed"
            ? "Failed"
            : stage === 3 || stage === null
              ? "To check"
              : "In progress"}
        </span>
      </div>
      <ReceiptStages bundle={bundle} />
      {bundle.pending_proposal_id && (
        <NavigationLink
          activePath="/"
          className="ui-button ui-button-primary"
          href={`/evidence?review=${bundle.id}`}
        >
          Check it
        </NavigationLink>
      )}
    </article>
  );
}

"""Project only structured names into the optional external classifier's state."""

from app.decision_shadow.client import DecisionState
from app.extraction.contracts import DocumentExtraction
from app.proposals.semantic_contracts import SemanticProposal


def shadow_state(
    *,
    origin: str,
    extraction: DocumentExtraction | None,
    candidate: SemanticProposal,
) -> DecisionState | None:
    if origin == "natural_language":
        for name in (
            candidate.transaction.merchant_display_name,
            candidate.transaction.source_name,
        ):
            if name and name.strip():
                return DecisionState(merchant=name)
        return None
    if origin != "evidence" or extraction is None:
        return None
    return DecisionState(
        merchant=extraction.merchant_raw.value if extraction.merchant_raw else "",
        items="\n".join(item.raw_description for item in extraction.items)[:16384],
    )

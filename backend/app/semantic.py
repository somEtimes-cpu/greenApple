"""Offline semantic mock and the mandatory private result-validation boundary."""

import asyncio
import os
from decimal import Decimal

from pydantic import TypeAdapter

from app.extraction_contracts import DocumentExtraction
from app.semantic_contracts import (
    AllocationCandidate,
    InterpretationContext,
    RawUserInput,
    ReviewReason,
    SemanticModelProvider,
    SemanticProposal,
    TransactionCandidate,
)

PROVIDER_TIMEOUT_SECONDS = 60
_RAW_USER_INPUT: TypeAdapter[str | None] = TypeAdapter(RawUserInput | None)


class SemanticError(Exception):
    def __init__(self) -> None:
        super().__init__("semantic_failed")


class MockSemanticProvider:
    async def interpret(
        self,
        *,
        extraction: DocumentExtraction | None,
        context: InterpretationContext,
        raw_user_input: str | None = None,
    ) -> SemanticProposal:
        total = extraction.total.value if extraction and extraction.total else None
        reasons: list[ReviewReason] = [
            "missing_date",
            "missing_direction",
            "missing_transaction_kind",
        ]
        allocations = []
        if total is None:
            reasons.extend(["missing_total", "missing_currency"])
        else:
            allocations.append(
                AllocationCandidate(
                    category_id=None,
                    category_name="Unclassified",
                    amount=total.amount,
                    confidence=Decimal("0"),
                    rationale_code="unclassified",
                )
            )
            reasons.append("unclassified")
        return SemanticProposal(
            transaction=TransactionCandidate(
                direction=None,
                transaction_kind=None,
                amount=total.amount if total else None,
                currency=total.currency if total else None,
                occurred_on=None,
            ),
            allocations=allocations,
            needs_review=True,
            review_reasons=reasons,
        )


async def interpret(
    provider: SemanticModelProvider,
    *,
    extraction: DocumentExtraction | None,
    context: InterpretationContext,
    raw_user_input: str | None = None,
) -> SemanticProposal:
    try:
        checked_extraction = (
            DocumentExtraction.model_validate(extraction, strict=True)
            if extraction is not None
            else None
        )
        checked_context = InterpretationContext.model_validate(context, strict=True)
        checked_input = _RAW_USER_INPUT.validate_python(raw_user_input, strict=True)
        async with asyncio.timeout(PROVIDER_TIMEOUT_SECONDS):
            result = await provider.interpret(
                extraction=checked_extraction,
                context=checked_context,
                raw_user_input=checked_input,
            )
        if type(result) is not SemanticProposal:
            raise SemanticError
        # Catch model_copy extras before a dump can discard them.
        validated = SemanticProposal.model_validate(result, strict=True)
        return SemanticProposal.model_validate(
            validated.model_dump(mode="python", warnings="error"), strict=True
        )
    except Exception:
        # Provider/validation failures may contain private text or amounts.
        raise SemanticError from None


def create_semantic_provider() -> SemanticModelProvider:
    if os.environ.get("SEMANTIC_PROVIDER", "mock") != "mock":
        raise ValueError("Invalid semantic provider configuration")
    return MockSemanticProvider()

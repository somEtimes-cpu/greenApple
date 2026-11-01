"""Offline semantic mock and the mandatory private result-validation boundary."""

import asyncio
import json
import os
from decimal import Decimal
from typing import Annotated

from pydantic import Field, JsonValue, TypeAdapter

from app.extraction.contracts import DocumentExtraction
from app.proposals.semantic_contracts import (
    AllocationCandidate,
    InterpretationContext,
    PersonalizationSources,
    RawUserInput,
    ReviewReason,
    SemanticModelProvider,
    SemanticProposal,
    SemanticUsage,
    TransactionCandidate,
)
from app.proposals.semantic_contracts import (
    SemanticResult as SemanticResult,
)

PROVIDER_TIMEOUT_SECONDS = 60
MAX_SEMANTIC_OUTPUT_BYTES = 4 * 1024 * 1024
_JSON: TypeAdapter[JsonValue] = TypeAdapter(JsonValue)
_RAW_USER_INPUT: TypeAdapter[str | None] = TypeAdapter(RawUserInput | None)
_PROMPT_VERSION: TypeAdapter[str | None] = TypeAdapter(
    Annotated[str, Field(min_length=1, max_length=64)] | None
)


class SemanticError(Exception):
    def __init__(self) -> None:
        super().__init__("semantic_failed")


class SemanticUnavailable(SemanticError):
    """A sanitized transient provider failure eligible for bounded job retries."""


def validate_semantic_result(result: SemanticResult) -> SemanticResult:
    """Revalidate at publication too: frozen containers can hold mutated models."""
    try:
        proposal = SemanticProposal.model_validate(result.proposal, strict=True)
        proposal = SemanticProposal.model_validate(
            proposal.model_dump(mode="python", warnings="error"), strict=True
        )
        raw = _JSON.validate_python(result.raw_output, strict=True)
        encoded = json.dumps(raw, allow_nan=False)
        if len(encoded.encode("utf-8")) > MAX_SEMANTIC_OUTPUT_BYTES:
            raise SemanticError
        if len(proposal.model_dump_json().encode("utf-8")) > MAX_SEMANTIC_OUTPUT_BYTES:
            raise SemanticError
        return SemanticResult(
            raw_output=json.loads(encoded),
            proposal=proposal,
            usage=SemanticUsage.model_validate(result.usage, strict=True),
            personalization_sources=PersonalizationSources.model_validate(
                result.personalization_sources, strict=True
            ),
            prompt_version=_PROMPT_VERSION.validate_python(
                result.prompt_version, strict=True
            ),
        )
    except Exception:
        raise SemanticError from None


class MockSemanticProvider:
    @property
    def provider(self) -> str:
        return "mock"

    @property
    def model_name(self) -> str:
        return "fixture"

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
) -> SemanticResult:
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
        if type(result) is SemanticProposal:
            # Catch model_copy extras before a dump can discard them.
            SemanticProposal.model_validate(result, strict=True)
            result = SemanticResult(
                raw_output=result.model_dump(mode="json", warnings="error"),
                proposal=result,
            )
        if type(result) is not SemanticResult:
            raise SemanticError
        return validate_semantic_result(result)
    except (SemanticUnavailable, TimeoutError):
        raise SemanticUnavailable from None
    except Exception:
        # Provider/validation failures may contain private text or amounts.
        raise SemanticError from None


def create_semantic_provider() -> SemanticModelProvider:
    match os.environ.get("SEMANTIC_PROVIDER", "mock"):
        case "mock":
            return MockSemanticProvider()
        case "gemini":
            from app.proposals.gemini import GeminiSemanticProvider

            return GeminiSemanticProvider(
                api_key=os.environ.get("GEMINI_API_KEY", ""),
                model=os.environ.get("GEMINI_SEMANTIC_MODEL", ""),
            )
        case _:
            raise ValueError("Invalid semantic provider configuration")

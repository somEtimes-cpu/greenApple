"""Proposal reads and explicit reviewed actions; private payloads stay out of errors."""

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import ValidationError
from sqlalchemy.exc import DataError, IntegrityError
from starlette.concurrency import run_in_threadpool

from app.auth.ledger import LedgerAccess
from app.auth.ledger_http import require_ledger_role
from app.http.errors import ErrorMap, GuardedRoute, mapped_error
from app.http.inputs import (
    no_query,
    parse_json_body,
    path_uuid,
    read_empty_body,
    read_json_body,
)
from app.http.rate_limits import limit_text_proposals, limit_writes
from app.http.responses import json_response
from app.http.schemas import request_schema
from app.http.session import run_in_session
from app.jobs.decision_shadow import enqueue_shadow
from app.proposals.context import (
    InterpretationContextUnavailable,
    build_interpretation_context,
)
from app.proposals.contracts import ProposalAccept
from app.proposals.semantic import SemanticError, SemanticUnavailable, interpret
from app.proposals.service import (
    ProposalNotFound,
    ProposalView,
    accept_proposal,
    get_proposal_for_ledger,
    reject_proposal,
)
from app.proposals.text_entry import TextProposalCreate, persist_text_proposal
from app.transactions.contracts import TransactionCreate, TransactionDetail
from app.transactions.http import (
    INVALID_TRANSACTION,
    TRANSACTION_ERRORS,
    read_transaction_body,
    run_transaction_operation,
)

router = APIRouter(
    prefix="/api/v1/ledgers/{ledger_id}/proposals",
    tags=["proposals"],
    route_class=GuardedRoute,
)


# Existing item clients reject unknown fields; PEI-065 owns exposing this metadata.
_PREFERENCE_METADATA = {
    "candidate": {"items": {"__all__": {"concept_key", "rationale_code"}}}
}

INVALID_TEXT = (422, "validation_error", "Invalid text proposal request.")
TEXT_ERRORS: ErrorMap = {
    SemanticUnavailable: (
        503,
        "semantic_unavailable",
        "Interpretation temporarily unavailable.",
    ),
    **{
        kind: (502, "semantic_failed", "Interpretation could not be completed.")
        for kind in (SemanticError, ValidationError, DataError, IntegrityError)
    },
    InterpretationContextUnavailable: (
        503,
        "semantic_unavailable",
        "Interpretation temporarily unavailable.",
    ),
    **TRANSACTION_ERRORS,
}


@router.post(
    "",
    dependencies=[Depends(limit_text_proposals)],
    response_model=ProposalView,
    status_code=201,
    openapi_extra=request_schema(TextProposalCreate.model_json_schema()),
)
async def post_text_proposal(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    no_query(request, invalid=INVALID_TEXT)
    data = parse_json_body(
        await read_json_body(
            request,
            max_bytes=65536,
            invalid=INVALID_TEXT,
            too_large=(
                413,
                "request_body_too_large",
                "Text proposal request too large.",
            ),
        ),
        TextProposalCreate.model_validate,
        invalid=INVALID_TEXT,
    )
    context = await run_in_session(
        request,
        lambda session: build_interpretation_context(
            session,
            access=access,
            now=datetime.now(UTC),
            merchant_hint=None,
            raw_user_input=data.text,
        ),
        TEXT_ERRORS,
    )
    provider = request.app.state.semantic_provider
    try:
        result = await interpret(
            provider, extraction=None, context=context, raw_user_input=data.text
        )
    except SemanticError as error:
        raise mapped_error(error, TEXT_ERRORS) from None
    view = await run_in_session(
        request,
        lambda session: persist_text_proposal(
            session=session,
            access=access,
            text=data.text,
            result=result,
            provider=provider,
            today=context.today,
        ),
        TEXT_ERRORS,
    )
    await run_in_threadpool(enqueue_shadow, access=access, proposal_id=view.id)
    return json_response(view, status=201, exclude=_PREFERENCE_METADATA)


@router.get("/{proposal_id}", response_model=ProposalView)
async def get_proposal(
    request: Request,
    proposal_id: str,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))],
) -> Response:
    target = path_uuid(proposal_id, canonical=False)
    result = await run_in_session(
        request,
        lambda session: get_proposal_for_ledger(
            session=session, access=access, proposal_id=target
        ),
        {ProposalNotFound: (404, "not_found", "Not found.")},
    )
    return json_response(result, exclude=_PREFERENCE_METADATA)


def _action_id(request: Request, proposal_id: str) -> UUID:
    target = path_uuid(proposal_id)
    no_query(request, invalid=(422, "validation_error", "Invalid proposal request."))
    return target


@router.post(
    "/{proposal_id}/accept",
    dependencies=[Depends(limit_writes)],
    response_model=TransactionDetail,
    status_code=201,
    responses={200: {"model": TransactionDetail, "description": "Already accepted."}},
    openapi_extra=request_schema(ProposalAccept.model_json_schema()),
)
async def post_accept_proposal(
    request: Request,
    proposal_id: str,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    target = _action_id(request, proposal_id)
    data = parse_json_body(
        await read_transaction_body(request),
        ProposalAccept.model_validate,
        invalid=INVALID_TRANSACTION,
        numbers="allow",
    )
    result, created = await run_transaction_operation(
        request,
        lambda session: accept_proposal(
            session=session,
            access=access,
            proposal_id=target,
            data=TransactionCreate.model_validate(data.model_dump(exclude={"items"})),
            items=data.items,
        ),
    )
    return json_response(result, status=201 if created else 200)


@router.post(
    "/{proposal_id}/reject",
    response_model=ProposalView,
    dependencies=[Depends(limit_writes)],
)
async def post_reject_proposal(
    request: Request,
    proposal_id: str,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    target = _action_id(request, proposal_id)
    await read_empty_body(request, invalid=INVALID_TRANSACTION)
    result = await run_transaction_operation(
        request,
        lambda session: reject_proposal(
            session=session, access=access, proposal_id=target
        ),
    )
    return json_response(result, exclude=_PREFERENCE_METADATA)

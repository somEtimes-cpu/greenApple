"""Proposal reads and explicit reviewed actions; private payloads stay out of errors."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response

from app.auth.ledger import LedgerAccess
from app.auth.ledger_http import require_ledger_role
from app.http.errors import GuardedRoute
from app.http.inputs import no_query, parse_json_body, path_uuid, read_empty_body
from app.http.schemas import request_schema
from app.http.session import run_in_session
from app.proposal_service import (
    ProposalNotFound,
    ProposalView,
    accept_proposal,
    get_proposal_for_ledger,
    reject_proposal,
)
from app.transaction_contracts import TransactionCreate, TransactionDetail
from app.transaction_http import (
    INVALID_TRANSACTION,
    read_transaction_body,
    run_transaction_operation,
)

router = APIRouter(
    prefix="/api/v1/ledgers/{ledger_id}/proposals",
    tags=["proposals"],
    route_class=GuardedRoute,
)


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
    return Response(
        result.model_dump_json(),
        media_type="application/json",
        headers={"Cache-Control": "no-store"},
    )


def _action_id(request: Request, proposal_id: str) -> UUID:
    target = path_uuid(proposal_id)
    no_query(request, invalid=(422, "validation_error", "Invalid proposal request."))
    return target


@router.post(
    "/{proposal_id}/accept",
    response_model=TransactionDetail,
    status_code=201,
    responses={200: {"model": TransactionDetail, "description": "Already accepted."}},
    openapi_extra=request_schema(TransactionCreate.model_json_schema()),
)
async def post_accept_proposal(
    request: Request,
    proposal_id: str,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    target = _action_id(request, proposal_id)
    data = parse_json_body(
        await read_transaction_body(request),
        TransactionCreate.model_validate,
        invalid=INVALID_TRANSACTION,
    )
    body, created = await run_transaction_operation(
        request,
        lambda session: accept_proposal(
            session=session, access=access, proposal_id=target, data=data
        ),
    )
    return Response(
        body,
        status_code=201 if created else 200,
        media_type="application/json",
        headers={"Cache-Control": "no-store"},
    )


@router.post("/{proposal_id}/reject", response_model=ProposalView)
async def post_reject_proposal(
    request: Request,
    proposal_id: str,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    target = _action_id(request, proposal_id)
    await read_empty_body(request, invalid=INVALID_TRANSACTION)
    body = await run_transaction_operation(
        request,
        lambda session: reject_proposal(
            session=session, access=access, proposal_id=target
        ),
    )
    return Response(
        body, media_type="application/json", headers={"Cache-Control": "no-store"}
    )

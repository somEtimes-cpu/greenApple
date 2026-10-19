"""Proposal reads and explicit reviewed actions; private payloads stay out of errors."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy.orm import Session

from app.auth.ledger import LedgerAccess
from app.auth.ledger_http import require_ledger_role
from app.proposal_service import (
    ProposalNotFound,
    ProposalView,
    accept_proposal,
    get_proposal_for_ledger,
    reject_proposal,
)
from app.transaction_contracts import TransactionCreate, TransactionDetail, parse_uuid
from app.transaction_http import (
    TransactionRoute,
    parse_transaction_body,
    read_empty_body,
    read_transaction_body,
    run_transaction_operation,
    transaction_failure,
    transaction_request_schema,
)

router = APIRouter(
    prefix="/api/v1/ledgers/{ledger_id}/proposals",
    tags=["proposals"],
    route_class=TransactionRoute,
)


@router.get("/{proposal_id}", response_model=ProposalView)
def get_proposal(
    request: Request,
    proposal_id: str,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))],
) -> Response:
    try:
        try:
            if len(proposal_id) != 36:
                raise ValueError
            target = UUID(proposal_id)
        except ValueError:
            raise ProposalNotFound from None
        with Session(request.app.state.provisioning_engine) as session:
            result = get_proposal_for_ledger(
                session=session, access=access, proposal_id=target
            )
        return Response(
            result.model_dump_json(),
            media_type="application/json",
            headers={"Cache-Control": "no-store"},
        )
    except ProposalNotFound:
        status, code, message = 404, "not_found", "Not found."
    except Exception:
        status, code, message = 500, "internal_error", "Internal error."
    return JSONResponse(
        {"error": {"code": code, "message": message, "details": {}}},
        status_code=status,
        headers={"Cache-Control": "no-store"},
    )


def _action_id(request: Request, proposal_id: str) -> UUID:
    try:
        target = parse_uuid(proposal_id)
    except (ValueError, TypeError):
        raise transaction_failure(404, "not_found", "Not found.") from None
    if request.url.query:
        raise transaction_failure(422, "validation_error", "Invalid proposal request.")
    return target


@router.post(
    "/{proposal_id}/accept",
    response_model=TransactionDetail,
    status_code=201,
    responses={200: {"model": TransactionDetail, "description": "Already accepted."}},
    openapi_extra=transaction_request_schema(TransactionCreate),
)
async def post_accept_proposal(
    request: Request,
    proposal_id: str,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    target = _action_id(request, proposal_id)
    data = parse_transaction_body(
        await read_transaction_body(request), TransactionCreate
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
    await read_empty_body(request)
    body = await run_transaction_operation(
        request,
        lambda session: reject_proposal(
            session=session, access=access, proposal_id=target
        ),
    )
    return Response(
        body, media_type="application/json", headers={"Cache-Control": "no-store"}
    )

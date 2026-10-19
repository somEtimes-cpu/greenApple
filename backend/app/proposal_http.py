"""Read-only proposal HTTP boundary; private payloads never appear in errors."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy.orm import Session

from app.auth.ledger import LedgerAccess
from app.auth.ledger_http import require_ledger_role
from app.proposal_service import ProposalNotFound, ProposalView, get_proposal_for_ledger

router = APIRouter(prefix="/api/v1/ledgers/{ledger_id}/proposals", tags=["proposals"])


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

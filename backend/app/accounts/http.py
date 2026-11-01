"""Recent-auth destructive actions, admitted before bounded private input parsing."""

import logging
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Engine

from app.accounts.cleanup import purge_pending
from app.accounts.service import (
    AccountUnavailable,
    ConfirmationMismatch,
    LastOwner,
    RecentAuthRequired,
    delete_ledger,
    delete_my_data,
    remove_member,
    require_recent_auth,
    set_mfa_required,
)
from app.auth.http import get_external_identity
from app.auth.identity import AuthenticationError, ExternalIdentity, require_aal2
from app.auth.ledger import InsufficientLedgerRole, LedgerAccess, LedgerNotFound
from app.auth.ledger_http import require_ledger_role
from app.http.errors import NOT_FOUND, ErrorMap, GuardedRoute
from app.http.inputs import (
    no_query,
    parse_model_json,
    path_uuid,
    read_empty_body,
    read_json_body,
)
from app.http.rate_limits import limit_writes
from app.http.schemas import request_schema
from app.http.session import run_in_session
from app.storage import EvidenceStorage

logger = logging.getLogger(__name__)
INVALID = (422, "validation_error", "Invalid account request.")
ERRORS: ErrorMap = {
    AuthenticationError: (401, "mfa_required", "Verify your authenticator."),
    LedgerNotFound: NOT_FOUND,
    InsufficientLedgerRole: (
        403,
        "insufficient_ledger_role",
        "Owner permission required.",
    ),
    AccountUnavailable: (503, "account_unavailable", "Account operation unavailable."),
    RecentAuthRequired: (
        401,
        "recent_auth_required",
        "Sign in again before deleting data.",
    ),
    ConfirmationMismatch: (
        422,
        "confirmation_mismatch",
        "Confirmation does not match.",
    ),
    LastOwner: (409, "last_owner", "The last owner must delete the ledger to leave."),
}


class AccountRoute(GuardedRoute):
    error_map = ERRORS


router = APIRouter(route_class=AccountRoute, dependencies=[Depends(limit_writes)])


class Confirmation(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    confirmation: str = Field(min_length=1, max_length=120)


class MfaPolicy(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    required: bool


@router.post(
    "/api/v1/me/mfa",
    status_code=204,
    openapi_extra=request_schema(MfaPolicy.model_json_schema()),
)
async def set_mfa_policy_route(
    request: Request,
    identity: Annotated[ExternalIdentity, Depends(get_external_identity)],
) -> Response:
    require_aal2(identity)
    no_query(request, invalid=INVALID)
    raw = await read_json_body(
        request,
        max_bytes=1024,
        invalid=INVALID,
        too_large=(413, "request_body_too_large", "Request too large."),
    )
    policy = parse_model_json(raw, MfaPolicy, invalid=INVALID)
    await run_in_session(
        request,
        lambda session: set_mfa_required(
            session=session, identity=identity, required=policy.required
        ),
        ERRORS,
    )
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


async def _confirmation(request: Request, identity: ExternalIdentity) -> str:
    require_recent_auth(identity)
    no_query(request, invalid=INVALID)
    raw = await read_json_body(
        request,
        max_bytes=1024,
        invalid=INVALID,
        too_large=(413, "request_body_too_large", "Request too large."),
    )
    return parse_model_json(raw, Confirmation, invalid=INVALID).confirmation


async def _cleanup(request: Request, ledger_ids: list[UUID]) -> None:
    # DB deletion is already committed: never tell clients it rolled back on IO failure.
    try:
        await purge_pending(
            engine=cast(Engine, request.app.state.provisioning_engine),
            storage=cast(EvidenceStorage | None, request.app.state.evidence_storage),
            ledger_ids=ledger_ids,
        )
    except Exception:
        logger.warning('{"event":"evidence_deletion_retry_unavailable"}')


@router.delete(
    "/api/v1/ledgers/{ledger_id}",
    status_code=204,
    openapi_extra=request_schema(Confirmation.model_json_schema()),
)
async def delete_ledger_route(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("owner"))],
    identity: Annotated[ExternalIdentity, Depends(get_external_identity)],
) -> Response:
    confirmation = await _confirmation(request, identity)
    deleted = await run_in_session(
        request,
        lambda session: delete_ledger(
            session=session,
            access=access,
            identity=identity,
            confirmation=confirmation,
        ),
        ERRORS,
    )
    await _cleanup(request, deleted)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.delete(
    "/api/v1/me",
    status_code=204,
    openapi_extra=request_schema(Confirmation.model_json_schema()),
)
async def delete_me_route(
    request: Request,
    identity: Annotated[ExternalIdentity, Depends(get_external_identity)],
) -> Response:
    confirmation = await _confirmation(request, identity)
    deleted = await run_in_session(
        request,
        lambda session: delete_my_data(
            session=session,
            identity=identity,
            confirmation=confirmation,
            require_aal2_for_enrolled=cast(
                bool, request.app.state.require_aal2_for_enrolled
            ),
        ),
        ERRORS,
    )
    await _cleanup(request, deleted)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.delete("/api/v1/ledgers/{ledger_id}/members/{user_id}", status_code=204)
async def remove_member_route(
    request: Request,
    user_id: str,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))],
    identity: Annotated[ExternalIdentity, Depends(get_external_identity)],
) -> Response:
    require_recent_auth(identity)
    no_query(request, invalid=INVALID)
    await read_empty_body(request, invalid=INVALID)
    target = path_uuid(user_id)
    await run_in_session(
        request,
        lambda session: remove_member(
            session=session,
            access=access,
            identity=identity,
            user_id=target,
        ),
        ERRORS,
    )
    return Response(status_code=204, headers={"Cache-Control": "no-store"})

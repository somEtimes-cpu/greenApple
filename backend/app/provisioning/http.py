import json
import logging
import time
from typing import Annotated, cast
from uuid import uuid4

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.accounts.identity import AccountDeleted
from app.auth.http import auth_error_response, get_external_identity
from app.auth.identity import AuthenticationError, ExternalIdentity
from app.http.errors import ApiError
from app.http.rate_limits import limit_auth_requests
from app.http.responses import json_response
from app.provisioning import ProvisioningStateConflict, ProvisioningUnavailable
from app.provisioning.service import MeResponse, provision_me
from app.provisioning.settings import ProvisioningSettings

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get(
    "/api/v1/me", response_model=MeResponse, dependencies=[Depends(limit_auth_requests)]
)
def me(
    request: Request,
    identity: Annotated[ExternalIdentity, Depends(get_external_identity)],
) -> Response:
    started = time.monotonic()
    outcome: str
    try:
        # No Session dependency can acquire a connection before authentication.
        with Session(cast(Engine, request.app.state.provisioning_engine)) as session:
            result, outcome = provision_me(
                identity=identity,
                session=session,
                settings=cast(
                    ProvisioningSettings, request.app.state.provisioning_settings
                ),
                trusted_issuer=cast(str, request.app.state.trusted_issuer),
                require_aal2_for_enrolled=cast(
                    bool, request.app.state.require_aal2_for_enrolled
                ),
            )
        response = json_response(result)
    except Exception as error:
        if isinstance(error, AuthenticationError):
            status, code, message, outcome = (
                401,
                "mfa_required",
                "Verify your authenticator.",
                "mfa_required",
            )
        elif isinstance(error, AccountDeleted):
            status, code, message, outcome = (
                403,
                "account_deleted",
                "Local account data has been deleted.",
                "deleted",
            )
        elif isinstance(error, ProvisioningStateConflict):
            status, code, message, outcome = (
                409,
                "provisioning_state_conflict",
                "Provisioning state conflict.",
                "conflict",
            )
        elif isinstance(error, ProvisioningUnavailable):
            status, code, message, outcome = (
                503,
                "provisioning_unavailable",
                "Provisioning unavailable.",
                "unavailable",
            )
        else:
            status, code, message, outcome = (
                500,
                "internal_error",
                "Internal error.",
                "internal_error",
            )
        _diagnostic(outcome, started)
        raise ApiError(status, code, message) from None
    _diagnostic(outcome, started)
    return response


def _diagnostic(outcome: str, started: float) -> None:
    logger.info(
        json.dumps(
            {
                "event": "login_provisioning",
                "outcome": outcome,
                "request_id": str(uuid4()),
                "duration_ms": round((time.monotonic() - started) * 1000),
            }
        )
    )


async def me_auth_error_response(request: Request, exc: Exception) -> JSONResponse:
    response = await auth_error_response(request, exc)
    if request.url.path == "/api/v1/me":
        response.headers["Cache-Control"] = "no-store"
    return response

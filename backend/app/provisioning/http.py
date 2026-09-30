import json
import logging
import time
from typing import Annotated, cast
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.auth.http import auth_error_response, get_external_identity
from app.auth.identity import ExternalIdentity
from app.provisioning import ProvisioningStateConflict, ProvisioningUnavailable
from app.provisioning.service import MeResponse, provision_me
from app.provisioning.settings import ProvisioningSettings

logger = logging.getLogger(__name__)
router = APIRouter()


class ProvisioningHTTPError(HTTPException):
    """Private errors scoped to the provisioning route."""


@router.get("/api/v1/me", response_model=MeResponse)
def me(
    request: Request,
    identity: Annotated[ExternalIdentity, Depends(get_external_identity)],
) -> Response:
    started = time.monotonic()
    outcome: str
    try:
        # No Session dependency can acquire a connection before authentication.
        with Session(cast(Engine, request.app.state.provisioning_engine)) as session:
            body, outcome = provision_me(
                identity=identity,
                session=session,
                settings=cast(
                    ProvisioningSettings, request.app.state.provisioning_settings
                ),
                trusted_issuer=cast(str, request.app.state.trusted_issuer),
            )
    except Exception as error:
        if isinstance(error, ProvisioningStateConflict):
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
        raise ProvisioningHTTPError(
            status_code=status,
            detail={"error": {"code": code, "message": message, "details": {}}},
            headers={"Retry-After": "1"} if status == 503 else None,
        ) from None
    _diagnostic(outcome, started)
    return Response(
        body, media_type="application/json", headers={"Cache-Control": "no-store"}
    )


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


async def provisioning_error_response(request: Request, exc: Exception) -> JSONResponse:
    error = cast(ProvisioningHTTPError, exc)
    return JSONResponse(
        error.detail,
        status_code=error.status_code,
        headers={**(error.headers or {}), "Cache-Control": "no-store"},
    )


async def me_auth_error_response(request: Request, exc: Exception) -> JSONResponse:
    response = await auth_error_response(request, exc)
    if request.url.path == "/api/v1/me":
        response.headers["Cache-Control"] = "no-store"
    return response

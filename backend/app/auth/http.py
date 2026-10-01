import asyncio
import json
import logging
import time
from typing import Annotated, cast
from uuid import uuid4

from fastapi import HTTPException, Request, Security
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.auth.identity import (
    AuthenticationError,
    ExternalIdentity,
    IdentityProviderUnavailable,
    IdentityVerifier,
)

logger = logging.getLogger(__name__)
bearer_scheme = HTTPBearer(auto_error=False)


class AuthHTTPError(HTTPException):
    """Scoped error envelope; unrelated application exceptions stay untouched."""


def extract_bearer_token(request: Request) -> str:
    raw_headers = cast(list[tuple[bytes, bytes]], request.scope["headers"])
    headers = [value for key, value in raw_headers if key.lower() == b"authorization"]
    if not headers:
        raise AuthenticationError("authentication_required")
    if len(headers) != 1:
        raise AuthenticationError("invalid_request")
    value = headers[0].decode("latin-1").strip(" \t")
    scheme, separator, token = value.partition(" ")
    if scheme.lower() != "bearer":
        if scheme.lower().startswith("bearer\t"):
            raise AuthenticationError("invalid_request")
        raise AuthenticationError("authentication_required")
    token = token.lstrip(" ")
    if (
        not separator
        or not token
        or len(token) > 16384
        or any(not 33 <= ord(c) <= 126 or c == "," for c in token)
    ):
        raise AuthenticationError("invalid_request")
    return token


async def get_external_identity(
    request: Request,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Security(bearer_scheme)
    ] = None,
) -> ExternalIdentity:
    # The security dependency supplies OpenAPI metadata, not authoritative parsing.
    started = time.monotonic()
    try:
        token = extract_bearer_token(request)
        verifier = cast(IdentityVerifier, request.app.state.identity_verifier)
        return await verifier.verify(token)
    except asyncio.CancelledError:
        raise
    except AuthenticationError as error:
        code = error.code
        challenge = (
            "Bearer" if code == "authentication_required" else f'Bearer error="{code}"'
        )
        raise AuthHTTPError(
            status_code=400 if code == "invalid_request" else 401,
            detail={
                "error": {
                    "code": code,
                    "message": "Authentication required or invalid.",
                    "details": {},
                }
            },
            headers={"WWW-Authenticate": challenge},
        ) from None
    except IdentityProviderUnavailable as error:
        raise AuthHTTPError(
            status_code=503,
            detail={
                "error": {
                    "code": "identity_provider_unavailable",
                    "message": "Identity verification unavailable.",
                    "details": {},
                }
            },
            headers={"Retry-After": str(error.retry_after_seconds)},
        ) from None
    except Exception:
        logger.error(
            json.dumps(
                {
                    "event": "authentication_internal_error",
                    "request_id": str(uuid4()),
                    "provider": "supabase",
                    "duration_ms": round((time.monotonic() - started) * 1000),
                }
            )
        )
        raise AuthHTTPError(
            status_code=500,
            detail={
                "error": {
                    "code": "internal_error",
                    "message": "Internal error.",
                    "details": {},
                }
            },
        ) from None


async def auth_error_response(request: Request, exc: Exception) -> JSONResponse:
    error = cast(AuthHTTPError, exc)
    return JSONResponse(
        error.detail,
        status_code=error.status_code,
        headers={**(error.headers or {}), "Cache-Control": "no-store"},
    )

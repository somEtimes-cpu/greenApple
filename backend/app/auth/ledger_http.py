import json
import logging
import re
import time
from collections.abc import Callable
from typing import Annotated, cast
from uuid import UUID, uuid4

from fastapi import Depends, Path, Request
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.auth.http import get_external_identity
from app.auth.identity import AuthenticationError, ExternalIdentity
from app.auth.ledger import (
    InsufficientLedgerRole,
    LedgerAccess,
    LedgerAuthorizationUnavailable,
    LedgerNotFound,
    Role,
    _validate_minimum_role,
    require_ledger_access,
    require_minimum_role,
)
from app.http.errors import ApiError

logger = logging.getLogger(__name__)
_UUID_PATTERN = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)


def _error(error: Exception, started: float) -> ApiError:
    if isinstance(error, AuthenticationError):
        status, code, message, outcome = (
            401,
            "mfa_required",
            "Verify your authenticator.",
            "mfa_required",
        )
    elif isinstance(error, LedgerNotFound):
        status, code, message, outcome = 404, "not_found", "Not found.", "not_found"
    elif isinstance(error, InsufficientLedgerRole):
        status, code, message, outcome = (
            403,
            "insufficient_ledger_role",
            "Insufficient ledger permission.",
            "insufficient_role",
        )
    elif isinstance(error, LedgerAuthorizationUnavailable):
        status, code, message, outcome = (
            503,
            "authorization_unavailable",
            "Authorization unavailable.",
            "unavailable",
        )
    else:
        status, code, message, outcome = (
            500,
            "internal_error",
            "Internal error.",
            "internal_error",
        )
    try:
        logger.warning(
            json.dumps(
                {
                    "event": "ledger_authorization",
                    "outcome": outcome,
                    "request_id": str(uuid4()),
                    "duration_ms": round((time.monotonic() - started) * 1000),
                }
            )
        )
    except Exception:
        # Diagnostics are not a permission source; logging failure preserves denial.
        pass
    return ApiError(status, code, message)


def _get_ledger_access(
    request: Request,
    ledger_id: Annotated[str, Path()],
    identity: Annotated[ExternalIdentity, Depends(get_external_identity)],
) -> LedgerAccess:
    """Internal shared resolver. Handlers must use an explicit role dependency."""
    started = time.monotonic()
    try:
        issuer = cast(str, request.app.state.trusted_issuer)
        if identity.issuer != issuer:
            raise ValueError("Identity verifier configuration mismatch")
        if len(ledger_id) != 36 or _UUID_PATTERN.fullmatch(ledger_id) is None:
            raise LedgerNotFound
        target = UUID(ledger_id)
        with Session(cast(Engine, request.app.state.provisioning_engine)) as session:
            access = require_ledger_access(
                identity=identity,
                ledger_id=target,
                minimum_role="viewer",
                session=session,
                trusted_issuer=issuer,
                require_aal2_for_enrolled=cast(
                    bool, request.app.state.require_aal2_for_enrolled
                ),
            )
        return access
    except Exception as error:
        raise _error(error, started) from None


def require_ledger_role(minimum_role: Role) -> Callable[..., LedgerAccess]:
    """Public HTTP boundary: every handler declares its own minimum role."""
    _validate_minimum_role(minimum_role)

    def require_role(
        access: Annotated[LedgerAccess, Depends(_get_ledger_access)],
    ) -> LedgerAccess:
        started = time.monotonic()
        try:
            require_minimum_role(access=access, minimum_role=minimum_role)
            return access
        except Exception as error:
            raise _error(error, started) from None

    return require_role

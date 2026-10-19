"""Authorized, bounded monthly reference transport with private failures."""

from functools import partial
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import ValidationError
from sqlalchemy.exc import DBAPIError
from starlette.requests import ClientDisconnect

from app.auth.ledger import InsufficientLedgerRole, LedgerAccess
from app.auth.ledger_http import require_ledger_role
from app.db.errors import database_unavailable
from app.http.errors import INTERNAL_ERROR, ApiError, ErrorMap, GuardedRoute
from app.http.inputs import (
    UUID_PATTERN,
    no_query,
    parse_json_body,
    path_uuid,
    query_values,
    read_empty_body,
    read_json_body,
)
from app.http.schemas import request_schema
from app.http.session import run_in_session
from app.monthly_target_contracts import (
    InvalidMonthlyTargetRequest,
    MonthlyTargetConflict,
    MonthlyTargetCreate,
    MonthlyTargetNotFound,
    MonthlyTargetPatch,
    MonthlyTargetResponse,
    MonthlyTargetStateConflict,
    MonthlyTargetUnavailable,
    TargetCleared,
    TargetSelectionQuery,
    TargetSelectionResponse,
)
from app.monthly_target_service import (
    clear_monthly_target,
    create_monthly_target,
    get_monthly_target,
    update_monthly_target,
)

MAX_MONTHLY_TARGET_BODY_BYTES = 4096
MAX_MONTHLY_TARGET_QUERY_BYTES = 4096


_INVALID = (422, "validation_error", "Invalid monthly reference request.")
_UNAVAILABLE = (
    503,
    "monthly_target_unavailable",
    "Monthly reference operation unavailable.",
)
_ERRORS: ErrorMap = {
    InvalidMonthlyTargetRequest: _INVALID,
    MonthlyTargetNotFound: (404, "not_found", "Not found."),
    InsufficientLedgerRole: (
        403,
        "insufficient_ledger_role",
        "Insufficient ledger permission.",
    ),
    MonthlyTargetConflict: (
        409,
        "monthly_target_conflict",
        "Monthly reference already exists.",
    ),
    MonthlyTargetStateConflict: (
        409,
        "monthly_target_state_conflict",
        "Stored monthly reference requires correction.",
    ),
    MonthlyTargetUnavailable: _UNAVAILABLE,
    DBAPIError: lambda error: _UNAVAILABLE
    if database_unavailable(error)
    else INTERNAL_ERROR,
    ClientDisconnect: None,
}
_read_body = partial(
    read_json_body,
    max_bytes=MAX_MONTHLY_TARGET_BODY_BYTES,
    invalid=_INVALID,
    too_large=(413, "request_body_too_large", "Monthly reference request too large."),
)
_run = partial(run_in_session, error_map=_ERRORS)

router = APIRouter(
    prefix="/api/v1/ledgers/{ledger_id}/monthly-targets",
    tags=["monthly-targets"],
    route_class=GuardedRoute,
)


def _selection(request: Request) -> TargetSelectionQuery:
    values = query_values(
        request,
        {"month", "currency"},
        invalid=_INVALID,
        max_bytes=MAX_MONTHLY_TARGET_QUERY_BYTES,
    )
    result = None
    try:
        result = TargetSelectionQuery.model_validate(values)
    except ValidationError:
        pass
    if result is None:
        raise ApiError(*_INVALID) from None
    return result


_ITEM_PARAMETERS = [
    {
        "name": "target_id",
        "in": "path",
        "required": True,
        "schema": {
            "type": "string",
            "format": "uuid",
            "pattern": "^" + UUID_PATTERN + "$",
        },
    }
]
_QUERY_PARAMETERS = [
    {"name": name, "in": "query", "required": True, "schema": schema}
    for name, schema in TargetSelectionQuery.model_json_schema()["properties"].items()
]


@router.get(
    "",
    response_model=TargetSelectionResponse,
    openapi_extra={"parameters": _QUERY_PARAMETERS},
)
async def get_monthly_target_response(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))],
) -> Response:
    selection = _selection(request)
    await read_empty_body(request, invalid=_INVALID)
    body = await _run(
        request,
        lambda session: get_monthly_target(
            access=access, session=session, selection=selection
        ),
    )
    return Response(
        body, media_type="application/json", headers={"Cache-Control": "no-store"}
    )


@router.post(
    "",
    status_code=201,
    response_model=MonthlyTargetResponse,
    openapi_extra=request_schema(MonthlyTargetCreate.model_json_schema()),
)
async def post_monthly_target(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    no_query(request, invalid=_INVALID)
    data = parse_json_body(
        await _read_body(request), MonthlyTargetCreate.model_validate, invalid=_INVALID
    )
    body = await _run(
        request,
        lambda session: create_monthly_target(
            access=access, session=session, data=data
        ),
    )
    return Response(
        body,
        status_code=201,
        media_type="application/json",
        headers={"Cache-Control": "no-store"},
    )


@router.patch(
    "/{target_id}",
    response_model=MonthlyTargetResponse,
    openapi_extra={
        **request_schema(MonthlyTargetPatch.model_json_schema()),
        "parameters": _ITEM_PARAMETERS,
    },
)
async def patch_monthly_target(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    target_id = path_uuid(request.path_params["target_id"])
    no_query(request, invalid=_INVALID)
    data = parse_json_body(
        await _read_body(request), MonthlyTargetPatch.model_validate, invalid=_INVALID
    )
    body = await _run(
        request,
        lambda session: update_monthly_target(
            access=access, session=session, target_id=target_id, data=data
        ),
    )
    return Response(
        body, media_type="application/json", headers={"Cache-Control": "no-store"}
    )


@router.delete(
    "/{target_id}",
    response_model=TargetCleared,
    openapi_extra={"parameters": _ITEM_PARAMETERS},
)
async def delete_monthly_target(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    target_id = path_uuid(request.path_params["target_id"])
    no_query(request, invalid=_INVALID)
    await read_empty_body(request, invalid=_INVALID)
    body = await _run(
        request,
        lambda session: clear_monthly_target(
            access=access, session=session, target_id=target_id
        ),
    )
    return Response(
        body, media_type="application/json", headers={"Cache-Control": "no-store"}
    )

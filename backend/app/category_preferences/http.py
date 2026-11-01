"""Membership precedes parsing, and success follows the resource commit."""

from functools import partial
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import ValidationError

from app.auth.ledger import InsufficientLedgerRole, LedgerAccess
from app.auth.ledger_http import require_ledger_role
from app.category_preferences.contracts import (
    PreferenceList,
    PreferenceQuery,
    PreferenceResponse,
    PreferenceWrite,
)
from app.category_preferences.service import (
    PreferenceConflict,
    PreferenceNotFound,
    PreferenceUnavailable,
    delete_preference,
    list_preferences,
    write_preference,
)
from app.http.errors import ApiError, ErrorMap
from app.http.inputs import (
    UUID_PATTERN,
    parse_model_json,
    path_uuid,
    query_values,
    read_empty_body,
    read_json_body,
)
from app.http.rate_limits import limit_writes
from app.http.responses import json_response
from app.http.schemas import request_schema
from app.http.session import run_in_session

router = APIRouter(
    prefix="/api/v1/ledgers/{ledger_id}/category-preferences",
    tags=["category-preferences"],
)
_INVALID = (422, "validation_error", "Invalid category preference request.")
_ERRORS: ErrorMap = {
    PreferenceNotFound: (404, "not_found", "Not found."),
    PreferenceConflict: (
        409,
        "preference_conflict",
        "Concept preference already exists.",
    ),
    PreferenceUnavailable: (
        503,
        "preference_unavailable",
        "Preference operation unavailable.",
    ),
    InsufficientLedgerRole: (
        403,
        "insufficient_ledger_role",
        "Insufficient ledger permission.",
    ),
}
_run = partial(run_in_session, error_map=_ERRORS)
_read = partial(
    read_json_body,
    max_bytes=4096,
    invalid=_INVALID,
    too_large=(413, "request_body_too_large", "Preference request too large."),
    strict_headers=False,
)


_ITEM_PARAMETERS = [
    {
        "name": "preference_id",
        "in": "path",
        "required": True,
        "schema": {
            "type": "string",
            "format": "uuid",
            "pattern": "^" + UUID_PATTERN + "$",
        },
    }
]


@router.get(
    "",
    response_model=PreferenceList,
    openapi_extra={
        "parameters": [
            {
                "name": "limit",
                "in": "query",
                "schema": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 100,
                    "default": 100,
                },
            },
            {
                "name": "after",
                "in": "query",
                "schema": {"type": "string", "format": "uuid"},
            },
        ]
    },
)
async def get_preferences(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))],
) -> Response:
    try:
        query = PreferenceQuery.model_validate(
            query_values(request, {"limit", "after"}, invalid=_INVALID)
        )
    except ValidationError:
        raise ApiError(*_INVALID) from None
    result = await _run(
        request,
        lambda session: list_preferences(
            session=session, access=access, limit=query.limit, after=query.after
        ),
    )
    return json_response(result)


@router.post(
    "",
    dependencies=[Depends(limit_writes)],
    status_code=201,
    response_model=PreferenceResponse,
    openapi_extra=request_schema(PreferenceWrite.model_json_schema()),
)
async def post_preference(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    query_values(request, set(), invalid=_INVALID)
    data = parse_model_json(await _read(request), PreferenceWrite, invalid=_INVALID)
    result = await _run(
        request,
        lambda session: write_preference(session=session, access=access, data=data),
    )
    return json_response(result, status=201)


@router.patch(
    "/{preference_id}",
    dependencies=[Depends(limit_writes)],
    response_model=PreferenceResponse,
    openapi_extra={
        **request_schema(PreferenceWrite.model_json_schema()),
        "parameters": _ITEM_PARAMETERS,
    },
)
async def patch_preference(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    preference_id = path_uuid(request.path_params["preference_id"])
    query_values(request, set(), invalid=_INVALID)
    data = parse_model_json(await _read(request), PreferenceWrite, invalid=_INVALID)
    result = await _run(
        request,
        lambda session: write_preference(
            session=session, access=access, data=data, preference_id=preference_id
        ),
    )
    return json_response(result)


@router.delete(
    "/{preference_id}",
    dependencies=[Depends(limit_writes)],
    status_code=204,
    openapi_extra={"parameters": _ITEM_PARAMETERS},
)
async def remove_preference(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    preference_id = path_uuid(request.path_params["preference_id"])
    query_values(request, set(), invalid=_INVALID)
    await read_empty_body(request, invalid=_INVALID)
    await _run(
        request,
        lambda session: delete_preference(
            session=session, access=access, preference_id=preference_id
        ),
    )
    return Response(status_code=204, headers={"Cache-Control": "no-store"})

"""Authorized category routes; raw input is parsed only after membership checks."""

from functools import partial
from typing import Annotated, Any, cast

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response

from app.auth.ledger import InsufficientLedgerRole, LedgerAccess
from app.auth.ledger_http import require_ledger_role
from app.category_contracts import (
    CategoryCreate,
    CategoryListResponse,
    CategoryPatch,
    CategoryResponse,
    CategoryStatus,
)
from app.category_service import (
    CategoryNameConflict,
    CategoryNotFound,
    CategoryUnavailable,
    SystemCategoryImmutable,
    create_category,
    deactivate_category,
    list_categories,
    update_category,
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
from app.http.schemas import request_schema
from app.http.session import run_in_session

router = APIRouter(prefix="/api/v1/ledgers/{ledger_id}/categories", tags=["categories"])
MAX_CATEGORY_BODY_BYTES = 4096


_INVALID = (422, "validation_error", "Invalid category request.")
_read_body = partial(
    read_json_body,
    max_bytes=MAX_CATEGORY_BODY_BYTES,
    invalid=_INVALID,
    too_large=(413, "request_body_too_large", "Category request too large."),
    strict_headers=False,
)
_ERRORS: ErrorMap = {
    CategoryNotFound: (404, "not_found", "Not found."),
    CategoryNameConflict: (
        409,
        "category_name_conflict",
        "Category name is unavailable.",
    ),
    SystemCategoryImmutable: (
        409,
        "category_system_immutable",
        "System category cannot be changed.",
    ),
    CategoryUnavailable: (
        503,
        "category_unavailable",
        "Category operation unavailable.",
    ),
    InsufficientLedgerRole: (
        403,
        "insufficient_ledger_role",
        "Insufficient ledger permission.",
    ),
}
_run = partial(run_in_session, error_map=_ERRORS)


def _query_status(request: Request, *, listing: bool) -> CategoryStatus:
    values = query_values(request, {"status"} if listing else set(), invalid=_INVALID)
    status = values.get("status", "active")
    if status not in {"active", "inactive", "all"}:
        raise ApiError(*_INVALID)
    return cast(CategoryStatus, status)


_RESPONSES: dict[int | str, dict[str, Any]] = {
    status: {"description": description}
    for status, description in {
        400: "Malformed authentication request.",
        401: "Authentication required or invalid.",
        403: "Insufficient ledger permission.",
        404: "Not found.",
        409: "Category name conflict or immutable system category.",
        413: "Category request too large.",
        415: "JSON content required.",
        422: "Invalid category request.",
        503: "Operation or verification unavailable.",
        500: "Internal error.",
    }.items()
}


_ITEM_PARAMETERS = [
    {
        "name": "category_id",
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
    response_model=CategoryListResponse,
    responses=_RESPONSES,
    openapi_extra={
        "parameters": [
            {
                "name": "status",
                "in": "query",
                "required": False,
                "schema": {
                    "type": "string",
                    "enum": ["active", "inactive", "all"],
                    "default": "active",
                },
            }
        ]
    },
)
async def get_categories(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))],
) -> Response:
    status = _query_status(request, listing=True)
    body = await _run(
        request,
        lambda session: list_categories(access=access, session=session, status=status),
    )
    return Response(
        body, media_type="application/json", headers={"Cache-Control": "no-store"}
    )


@router.post(
    "",
    status_code=201,
    response_model=CategoryResponse,
    responses=_RESPONSES,
    openapi_extra=request_schema(CategoryCreate.model_json_schema()),
)
async def post_category(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    _query_status(request, listing=False)
    raw = await _read_body(request)
    data = parse_model_json(raw, CategoryCreate, invalid=_INVALID)
    body = await _run(
        request,
        lambda session: create_category(access=access, session=session, data=data),
    )
    return Response(
        body,
        status_code=201,
        media_type="application/json",
        headers={"Cache-Control": "no-store"},
    )


@router.patch(
    "/{category_id}",
    response_model=CategoryResponse,
    responses=_RESPONSES,
    openapi_extra={
        **request_schema(CategoryPatch.model_json_schema()),
        "parameters": _ITEM_PARAMETERS,
    },
)
async def patch_category(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    category_id = path_uuid(request.path_params["category_id"])
    _query_status(request, listing=False)
    raw = await _read_body(request)
    data = parse_model_json(raw, CategoryPatch, invalid=_INVALID)
    body = await _run(
        request,
        lambda session: update_category(
            access=access, session=session, category_id=category_id, data=data
        ),
    )
    return Response(
        body, media_type="application/json", headers={"Cache-Control": "no-store"}
    )


@router.delete(
    "/{category_id}",
    status_code=204,
    response_class=Response,
    responses=_RESPONSES,
    openapi_extra={"parameters": _ITEM_PARAMETERS},
)
async def delete_category(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    category_id = path_uuid(request.path_params["category_id"])
    _query_status(request, listing=False)
    await read_empty_body(request, invalid=_INVALID)
    await _run(
        request,
        lambda session: deactivate_category(
            access=access, session=session, category_id=category_id
        ),
    )
    return Response(status_code=204, headers={"Cache-Control": "no-store"})

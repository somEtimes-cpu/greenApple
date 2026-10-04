"""Authorized category routes; raw input is parsed only after membership checks."""

import re
from collections.abc import Callable
from typing import Annotated, Any, cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError
from sqlalchemy import Engine
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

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

router = APIRouter(prefix="/api/v1/ledgers/{ledger_id}/categories", tags=["categories"])
MAX_CATEGORY_BODY_BYTES = 4096
_UUID = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)


class CategoryHTTPError(HTTPException):
    """Fixed, payload-free errors scoped to these routes."""


def _failure(status: int, code: str, message: str) -> CategoryHTTPError:
    return CategoryHTTPError(
        status_code=status,
        detail={"error": {"code": code, "message": message, "details": {}}},
        headers={"Retry-After": "1"} if status == 503 else None,
    )


def _invalid() -> CategoryHTTPError:
    return _failure(422, "validation_error", "Invalid category request.")


def _category_id(request: Request) -> UUID:
    raw = request.path_params["category_id"]
    if not isinstance(raw, str) or _UUID.fullmatch(raw) is None:
        raise _failure(404, "not_found", "Not found.")
    return UUID(raw)


def _query_status(request: Request, *, listing: bool) -> CategoryStatus:
    entries = request.query_params.multi_items()
    if not entries:
        return "active"
    if (
        not listing
        or len(entries) != 1
        or entries[0][0] != "status"
        or entries[0][1] not in {"active", "inactive", "all"}
    ):
        raise _invalid()
    return cast(CategoryStatus, entries[0][1])


async def _read_category_body(request: Request) -> bytes:
    media = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    encoding = request.headers.get("content-encoding", "identity").strip().lower()
    if media != "application/json" or encoding != "identity":
        raise _failure(415, "unsupported_media_type", "JSON content required.")
    declared = request.headers.get("content-length")
    digits = declared.lstrip("0") if declared is not None else ""
    if (
        declared is not None
        and re.fullmatch(r"[0-9]+", declared)
        and (len(digits) > 4 or (digits and int(digits) > MAX_CATEGORY_BODY_BYTES))
    ):
        raise _failure(413, "request_body_too_large", "Category request too large.")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_CATEGORY_BODY_BYTES:
            raise _failure(413, "request_body_too_large", "Category request too large.")
        body.extend(chunk)
    return bytes(body)


async def _run[T](request: Request, operation: Callable[[Session], T]) -> T:
    def worker() -> T:
        with Session(cast(Engine, request.app.state.provisioning_engine)) as session:
            return operation(session)

    try:
        return await run_in_threadpool(worker)
    except Exception as error:
        if isinstance(error, CategoryNotFound):
            failure = _failure(404, "not_found", "Not found.")
        elif isinstance(error, CategoryNameConflict):
            failure = _failure(
                409, "category_name_conflict", "Category name is unavailable."
            )
        elif isinstance(error, SystemCategoryImmutable):
            failure = _failure(
                409, "category_system_immutable", "System category cannot be changed."
            )
        elif isinstance(error, CategoryUnavailable):
            failure = _failure(
                503, "category_unavailable", "Category operation unavailable."
            )
        elif isinstance(error, InsufficientLedgerRole):
            failure = _failure(
                403, "insufficient_ledger_role", "Insufficient ledger permission."
            )
        else:
            failure = _failure(500, "internal_error", "Internal error.")
        raise failure from None


async def category_error_response(request: Request, exc: Exception) -> JSONResponse:
    error = cast(CategoryHTTPError, exc)
    return JSONResponse(
        error.detail,
        status_code=error.status_code,
        headers={**(error.headers or {}), "Cache-Control": "no-store"},
    )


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


def _request_schema(
    model: type[CategoryCreate] | type[CategoryPatch],
) -> dict[str, object]:
    return {
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": model.model_json_schema()}},
        }
    }


_ITEM_PARAMETERS = [
    {
        "name": "category_id",
        "in": "path",
        "required": True,
        "schema": {
            "type": "string",
            "format": "uuid",
            "pattern": "^" + _UUID.pattern + "$",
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
    openapi_extra=_request_schema(CategoryCreate),
)
async def post_category(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    _query_status(request, listing=False)
    raw = await _read_category_body(request)
    try:
        data = CategoryCreate.model_validate_json(raw)
    except ValidationError:
        raise _invalid() from None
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
        **_request_schema(CategoryPatch),
        "parameters": _ITEM_PARAMETERS,
    },
)
async def patch_category(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    category_id = _category_id(request)
    _query_status(request, listing=False)
    raw = await _read_category_body(request)
    try:
        data = CategoryPatch.model_validate_json(raw)
    except ValidationError:
        raise _invalid() from None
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
    category_id = _category_id(request)
    _query_status(request, listing=False)
    async for chunk in request.stream():
        if chunk:
            raise _invalid()
    await _run(
        request,
        lambda session: deactivate_category(
            access=access, session=session, category_id=category_id
        ),
    )
    return Response(status_code=204, headers={"Cache-Control": "no-store"})

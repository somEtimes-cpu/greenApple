"""Authorized, bounded monthly reference transport with private failures."""

import json
import re
from collections.abc import Callable, Coroutine
from typing import Annotated, Any, cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from fastapi.routing import APIRoute
from pydantic import ValidationError
from sqlalchemy import Engine
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from app.auth.ledger import InsufficientLedgerRole, LedgerAccess
from app.auth.ledger_http import require_ledger_role
from app.db.errors import database_unavailable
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
_UUID = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)


class MonthlyTargetHTTPError(HTTPException):
    """Fixed, payload-free errors scoped to monthly references."""


def _failure(status: int, code: str, message: str) -> MonthlyTargetHTTPError:
    return MonthlyTargetHTTPError(
        status_code=status,
        detail={"error": {"code": code, "message": message, "details": {}}},
        headers={"Retry-After": "1"} if status == 503 else None,
    )


def _invalid() -> MonthlyTargetHTTPError:
    return _failure(422, "validation_error", "Invalid monthly reference request.")


class _MonthlyTargetRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original = super().get_route_handler()

        async def guarded(request: Request) -> Response:
            try:
                return await original(request)
            except (HTTPException, ClientDisconnect):
                raise
            except Exception:
                pass
            raise _failure(500, "internal_error", "Internal error.") from None

        return guarded


router = APIRouter(
    prefix="/api/v1/ledgers/{ledger_id}/monthly-targets",
    tags=["monthly-targets"],
    route_class=_MonthlyTargetRoute,
)


def _item_id(request: Request) -> UUID:
    raw = request.path_params["target_id"]
    if not isinstance(raw, str) or _UUID.fullmatch(raw) is None:
        raise _failure(404, "not_found", "Not found.")
    return UUID(raw)


def _selection(request: Request) -> TargetSelectionQuery:
    if len(request.scope.get("query_string", b"")) > MAX_MONTHLY_TARGET_QUERY_BYTES:
        raise _invalid()
    entries = request.query_params.multi_items()
    if len(entries) != 2 or {name for name, _ in entries} != {"month", "currency"}:
        raise _invalid()
    result = None
    try:
        result = TargetSelectionQuery.model_validate(dict(entries))
    except ValidationError:
        pass
    if result is None:
        raise _invalid() from None
    return result


def _no_query(request: Request) -> None:
    if request.scope.get("query_string", b""):
        raise _invalid()


async def _empty_body(request: Request) -> None:
    async for chunk in request.stream():
        if chunk:
            raise _invalid()


async def _read_body(request: Request) -> bytes:
    media = request.headers.getlist("content-type")
    encoding = request.headers.getlist("content-encoding")
    if (
        len(media) != 1
        or re.fullmatch(
            r'application/json(?:\s*;\s*charset\s*=\s*(?:utf-8|"utf-8"))?',
            media[0].strip(),
            flags=re.IGNORECASE,
        )
        is None
        or len(encoding) > 1
        or (encoding and encoding[0].strip().lower() != "identity")
    ):
        raise _failure(415, "unsupported_media_type", "JSON content required.")
    lengths = request.headers.getlist("content-length")
    if len(lengths) > 1:
        raise _invalid()
    if lengths:
        # Content-Length is only an early hint; streamed bytes remain authoritative.
        declared = lengths[0]
        if not 1 <= len(declared) <= 20 or re.fullmatch(r"[0-9]+", declared) is None:
            raise _invalid()
        if int(declared) > MAX_MONTHLY_TARGET_BODY_BYTES:
            raise _failure(
                413, "request_body_too_large", "Monthly reference request too large."
            )
    body = bytearray()
    async for chunk in request.stream():
        if len(chunk) > MAX_MONTHLY_TARGET_BODY_BYTES - len(body):
            raise _failure(
                413, "request_body_too_large", "Monthly reference request too large."
            )
        body.extend(chunk)
    return bytes(body)


def _pairs(entries: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for name, value in entries:
        if name in result:
            raise ValueError("Duplicate monthly reference field")
        result[name] = value
    return result


def _no_number(raw: str) -> Any:
    raise ValueError("Monthly reference numeric tokens are not accepted")


def _parse[T: MonthlyTargetCreate | MonthlyTargetPatch](
    raw: bytes, model: type[T]
) -> T:
    result = None
    try:
        values = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_pairs,
            parse_int=_no_number,
            parse_float=_no_number,
            parse_constant=_no_number,
        )
        if not isinstance(values, dict):
            raise ValueError("Monthly reference object required")
        result = model.model_validate(values)
    except (ValueError, TypeError, RecursionError, OverflowError):
        pass
    if result is None:
        raise _invalid() from None
    return cast(T, result)


def _service_failure(error: Exception) -> MonthlyTargetHTTPError:
    if isinstance(error, InvalidMonthlyTargetRequest):
        return _invalid()
    if isinstance(error, MonthlyTargetNotFound):
        return _failure(404, "not_found", "Not found.")
    if isinstance(error, InsufficientLedgerRole):
        return _failure(
            403, "insufficient_ledger_role", "Insufficient ledger permission."
        )
    if isinstance(error, MonthlyTargetConflict):
        return _failure(
            409, "monthly_target_conflict", "Monthly reference already exists."
        )
    if isinstance(error, MonthlyTargetStateConflict):
        return _failure(
            409,
            "monthly_target_state_conflict",
            "Stored monthly reference requires correction.",
        )
    if isinstance(error, MonthlyTargetUnavailable) or (
        isinstance(error, DBAPIError) and database_unavailable(error)
    ):
        return _failure(
            503,
            "monthly_target_unavailable",
            "Monthly reference operation unavailable.",
        )
    return _failure(500, "internal_error", "Internal error.")


async def _run(request: Request, operation: Callable[[Session], bytes]) -> bytes:
    def worker() -> bytes:
        with Session(cast(Engine, request.app.state.provisioning_engine)) as session:
            return operation(session)

    try:
        return await run_in_threadpool(worker)
    except ClientDisconnect:
        raise
    except Exception as error:
        failure = _service_failure(error)
    # Session and owner have unwound; BaseException cancellation still propagates.
    raise failure from None


async def monthly_target_error_response(
    request: Request, exc: Exception
) -> JSONResponse:
    error = cast(MonthlyTargetHTTPError, exc)
    return JSONResponse(
        error.detail,
        status_code=error.status_code,
        headers={**(error.headers or {}), "Cache-Control": "no-store"},
    )


def _request_schema(
    model: type[MonthlyTargetCreate] | type[MonthlyTargetPatch],
) -> dict[str, Any]:
    # Document the DTO without enabling FastAPI's pre-authorization body parsing.
    return {
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": model.model_json_schema()}},
        }
    }


_ITEM_PARAMETERS = [
    {
        "name": "target_id",
        "in": "path",
        "required": True,
        "schema": {
            "type": "string",
            "format": "uuid",
            "pattern": "^" + _UUID.pattern + "$",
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
    await _empty_body(request)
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
    openapi_extra=_request_schema(MonthlyTargetCreate),
)
async def post_monthly_target(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    _no_query(request)
    data = _parse(await _read_body(request), MonthlyTargetCreate)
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
        **_request_schema(MonthlyTargetPatch),
        "parameters": _ITEM_PARAMETERS,
    },
)
async def patch_monthly_target(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    target_id = _item_id(request)
    _no_query(request)
    data = _parse(await _read_body(request), MonthlyTargetPatch)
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
    target_id = _item_id(request)
    _no_query(request)
    await _empty_body(request)
    body = await _run(
        request,
        lambda session: clear_monthly_target(
            access=access, session=session, target_id=target_id
        ),
    )
    return Response(
        body, media_type="application/json", headers={"Cache-Control": "no-store"}
    )

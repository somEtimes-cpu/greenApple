"""Authorized, bounded payment metadata parsing; no request/exception logging."""

import json
import re
from collections.abc import Callable
from typing import Annotated, Any, cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import TypeAdapter, ValidationError
from sqlalchemy import Engine
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.auth.ledger import InsufficientLedgerRole, LedgerAccess
from app.auth.ledger_http import require_ledger_role
from app.payment_method_contracts import (
    PaymentMethodCreate,
    PaymentMethodListResponse,
    PaymentMethodPatch,
    PaymentMethodResponse,
    PaymentMethodStatus,
)
from app.payment_method_service import (
    InvalidPaymentMethodRequest,
    PaymentMethodCashConflict,
    PaymentMethodNotFound,
    PaymentMethodUnavailable,
    create_payment_method,
    deactivate_payment_method,
    list_payment_methods,
    update_payment_method,
)

router = APIRouter(
    prefix="/api/v1/ledgers/{ledger_id}/payment-methods", tags=["payment-methods"]
)
MAX_PAYMENT_METHOD_BODY_BYTES = 4096
_UUID = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
_CREATE: TypeAdapter[PaymentMethodCreate] = TypeAdapter(PaymentMethodCreate)


class PaymentMethodHTTPError(HTTPException):
    """Fixed payload-free route errors."""


def _failure(status: int, code: str, message: str) -> PaymentMethodHTTPError:
    return PaymentMethodHTTPError(
        status_code=status,
        detail={"error": {"code": code, "message": message, "details": {}}},
        headers={"Retry-After": "1"} if status == 503 else None,
    )


def _invalid() -> PaymentMethodHTTPError:
    return _failure(422, "validation_error", "Invalid payment method request.")


def _payment_method_id(request: Request) -> UUID:
    raw = request.path_params["payment_method_id"]
    if not isinstance(raw, str) or _UUID.fullmatch(raw) is None:
        raise _failure(404, "not_found", "Not found.")
    return UUID(raw)


def _query_status(request: Request, *, listing: bool) -> PaymentMethodStatus:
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
    return cast(PaymentMethodStatus, entries[0][1])


async def _read_payment_body(request: Request) -> bytes:
    media = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    encoding = request.headers.get("content-encoding", "identity").strip().lower()
    if media != "application/json" or encoding != "identity":
        raise _failure(415, "unsupported_media_type", "JSON content required.")
    declared = request.headers.get("content-length")
    digits = declared.lstrip("0") if declared is not None else ""
    if (
        declared is not None
        and re.fullmatch(r"[0-9]+", declared)
        and (
            len(digits) > 4 or (digits and int(digits) > MAX_PAYMENT_METHOD_BODY_BYTES)
        )
    ):
        raise _failure(
            413, "request_body_too_large", "Payment method request too large."
        )
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_PAYMENT_METHOD_BODY_BYTES:
            raise _failure(
                413, "request_body_too_large", "Payment method request too large."
            )
        body.extend(chunk)
    return bytes(body)


def _pairs(entries: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in entries:
        if key in result:
            raise ValueError("Invalid JSON")
        result[key] = value
    return result


def _constant(value: str) -> Any:
    raise ValueError("Invalid JSON")


def _json(raw: bytes) -> Any:
    try:
        return json.loads(
            raw.decode("utf-8"), object_pairs_hook=_pairs, parse_constant=_constant
        )
    except (ValueError, RecursionError):
        raise _invalid() from None


async def _run[T](request: Request, operation: Callable[[Session], T]) -> T:
    def worker() -> T:
        with Session(cast(Engine, request.app.state.provisioning_engine)) as session:
            return operation(session)

    try:
        return await run_in_threadpool(worker)
    except Exception as error:
        if isinstance(error, PaymentMethodNotFound):
            failure = _failure(404, "not_found", "Not found.")
        elif isinstance(error, PaymentMethodCashConflict):
            failure = _failure(
                409,
                "payment_method_cash_conflict",
                "Cash payment method already exists.",
            )
        elif isinstance(error, InvalidPaymentMethodRequest):
            failure = _invalid()
        elif isinstance(error, PaymentMethodUnavailable):
            failure = _failure(
                503,
                "payment_method_unavailable",
                "Payment method operation unavailable.",
            )
        elif isinstance(error, InsufficientLedgerRole):
            failure = _failure(
                403, "insufficient_ledger_role", "Insufficient ledger permission."
            )
        else:
            failure = _failure(500, "internal_error", "Internal error.")
        raise failure from None


async def payment_method_error_response(
    request: Request, exc: Exception
) -> JSONResponse:
    error = cast(PaymentMethodHTTPError, exc)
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
        409: "Cash singleton occupied.",
        413: "Payment method request too large.",
        415: "JSON content required.",
        422: "Invalid payment method request.",
        503: "Operation or verification unavailable.",
        500: "Internal error.",
    }.items()
}
_ITEM_PARAMETERS = [
    {
        "name": "payment_method_id",
        "in": "path",
        "required": True,
        "schema": {
            "type": "string",
            "format": "uuid",
            "pattern": "^" + _UUID.pattern + "$",
        },
    }
]


def _request_schema(schema: dict[str, Any]) -> dict[str, Any]:
    # Inline local $defs under components because FastAPI doesn't relocate them
    # from a raw request schema. Resolve references without enabling body parsing.
    defs = schema.pop("$defs", {})

    def inline(value: Any) -> Any:
        if isinstance(value, dict):
            if "$ref" in value and value["$ref"].startswith("#/$defs/"):
                return inline(defs[value["$ref"].split("/")[-1]])
            return {
                key: inline(item)
                for key, item in value.items()
                if key != "discriminator"
            }
        if isinstance(value, list):
            return [inline(item) for item in value]
        return value

    return {
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": inline(schema)}},
        }
    }


@router.get(
    "",
    response_model=PaymentMethodListResponse,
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
async def get_payment_methods(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))],
) -> Response:
    status = _query_status(request, listing=True)
    body = await _run(
        request,
        lambda session: list_payment_methods(
            access=access, session=session, status=status
        ),
    )
    return Response(
        body, media_type="application/json", headers={"Cache-Control": "no-store"}
    )


@router.post(
    "",
    status_code=201,
    response_model=PaymentMethodResponse,
    responses=_RESPONSES,
    openapi_extra=_request_schema(_CREATE.json_schema()),
)
async def post_payment_method(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    _query_status(request, listing=False)
    raw = await _read_payment_body(request)
    try:
        data = _CREATE.validate_python(_json(raw))
    except ValidationError:
        raise _invalid() from None
    body = await _run(
        request,
        lambda session: create_payment_method(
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
    "/{payment_method_id}",
    response_model=PaymentMethodResponse,
    responses=_RESPONSES,
    openapi_extra={
        **_request_schema(PaymentMethodPatch.model_json_schema()),
        "parameters": _ITEM_PARAMETERS,
    },
)
async def patch_payment_method(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    key = _payment_method_id(request)
    _query_status(request, listing=False)
    raw = await _read_payment_body(request)
    try:
        data = PaymentMethodPatch.model_validate(_json(raw))
    except ValidationError:
        raise _invalid() from None
    body = await _run(
        request,
        lambda session: update_payment_method(
            access=access, session=session, payment_method_id=key, data=data
        ),
    )
    return Response(
        body, media_type="application/json", headers={"Cache-Control": "no-store"}
    )


@router.delete(
    "/{payment_method_id}",
    status_code=204,
    response_class=Response,
    responses=_RESPONSES,
    openapi_extra={"parameters": _ITEM_PARAMETERS},
)
async def delete_payment_method(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    key = _payment_method_id(request)
    _query_status(request, listing=False)
    async for chunk in request.stream():
        if chunk:
            raise _invalid()
    await _run(
        request,
        lambda session: deactivate_payment_method(
            access=access, session=session, payment_method_id=key
        ),
    )
    return Response(status_code=204, headers={"Cache-Control": "no-store"})

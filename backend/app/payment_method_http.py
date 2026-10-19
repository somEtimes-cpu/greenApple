"""Authorized, bounded payment metadata parsing; no request/exception logging."""

from functools import partial
from typing import Annotated, Any, cast

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import TypeAdapter

from app.auth.ledger import InsufficientLedgerRole, LedgerAccess
from app.auth.ledger_http import require_ledger_role
from app.http.errors import ApiError, ErrorMap
from app.http.inputs import (
    UUID_PATTERN,
    parse_json_body,
    path_uuid,
    query_values,
    read_empty_body,
    read_json_body,
)
from app.http.schemas import request_schema
from app.http.session import run_in_session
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

_CREATE: TypeAdapter[PaymentMethodCreate] = TypeAdapter(PaymentMethodCreate)


_INVALID = (422, "validation_error", "Invalid payment method request.")
_read_body = partial(
    read_json_body,
    max_bytes=MAX_PAYMENT_METHOD_BODY_BYTES,
    invalid=_INVALID,
    too_large=(413, "request_body_too_large", "Payment method request too large."),
    strict_headers=False,
)
_ERRORS: ErrorMap = {
    PaymentMethodNotFound: (404, "not_found", "Not found."),
    PaymentMethodCashConflict: (
        409,
        "payment_method_cash_conflict",
        "Cash payment method already exists.",
    ),
    InvalidPaymentMethodRequest: _INVALID,
    PaymentMethodUnavailable: (
        503,
        "payment_method_unavailable",
        "Payment method operation unavailable.",
    ),
    InsufficientLedgerRole: (
        403,
        "insufficient_ledger_role",
        "Insufficient ledger permission.",
    ),
}
_run = partial(run_in_session, error_map=_ERRORS)


def _query_status(request: Request, *, listing: bool) -> PaymentMethodStatus:
    values = query_values(request, {"status"} if listing else set(), invalid=_INVALID)
    status = values.get("status", "active")
    if status not in {"active", "inactive", "all"}:
        raise ApiError(*_INVALID)
    return cast(PaymentMethodStatus, status)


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
            "pattern": "^" + UUID_PATTERN + "$",
        },
    }
]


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
    openapi_extra=request_schema(_CREATE.json_schema()),
)
async def post_payment_method(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    _query_status(request, listing=False)
    raw = await _read_body(request)
    data = parse_json_body(
        raw, _CREATE.validate_python, invalid=_INVALID, numbers="allow"
    )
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
        **request_schema(PaymentMethodPatch.model_json_schema()),
        "parameters": _ITEM_PARAMETERS,
    },
)
async def patch_payment_method(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    key = path_uuid(request.path_params["payment_method_id"])
    _query_status(request, listing=False)
    raw = await _read_body(request)
    data = parse_json_body(
        raw, PaymentMethodPatch.model_validate, invalid=_INVALID, numbers="allow"
    )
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
    key = path_uuid(request.path_params["payment_method_id"])
    _query_status(request, listing=False)
    await read_empty_body(request, invalid=_INVALID)
    await _run(
        request,
        lambda session: deactivate_payment_method(
            access=access, session=session, payment_method_id=key
        ),
    )
    return Response(status_code=204, headers={"Cache-Control": "no-store"})

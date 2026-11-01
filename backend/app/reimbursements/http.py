"""Post-authorization bounded reimbursement transport; publish only after commit."""

import re
from functools import partial
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response

from app.auth.ledger import InsufficientLedgerRole, LedgerAccess, LedgerNotFound
from app.auth.ledger_http import require_ledger_role
from app.http.errors import ApiError, ErrorMap, GuardedRoute
from app.http.inputs import (
    parse_json_body,
    path_uuid,
    query_values,
    read_empty_body,
    read_json_body,
)
from app.http.rate_limits import limit_writes
from app.http.responses import json_response
from app.http.schemas import request_schema
from app.http.session import run_in_session
from app.reimbursements import service
from app.reimbursements.contracts import (
    ExpensePut,
    GroupCreate,
    GroupDetail,
    GroupListQuery,
    GroupPage,
    GroupPatch,
    GroupStatusChange,
    InvalidReimbursement,
    MemberQuery,
    PaymentPut,
    PaymentPutResult,
    ReimbursementConflict,
    ReimbursementLimitExceeded,
)
from app.transactions.contracts import (
    InvalidTransactionRequest,
    TransactionNotFound,
    TransactionUnavailable,
    TransactionVoided,
)

INVALID = (422, "validation_error", "Invalid reimbursement request.")
ERRORS: ErrorMap = {
    InvalidTransactionRequest: INVALID,
    InvalidReimbursement: (
        422,
        "invalid_reimbursement",
        "Invalid reimbursement amounts or member.",
    ),
    ReimbursementLimitExceeded: (
        422,
        "reimbursement_limit_exceeded",
        "Reimbursement total exceeds the transaction amount.",
    ),
    ReimbursementConflict: (
        409,
        "reimbursement_conflict",
        "Reimbursement state is incompatible.",
    ),
    TransactionVoided: (
        409,
        "transaction_voided",
        "Voided transaction cannot be attached.",
    ),
    TransactionNotFound: (404, "not_found", "Not found."),
    LedgerNotFound: (404, "not_found", "Not found."),
    InsufficientLedgerRole: (
        403,
        "insufficient_ledger_role",
        "Insufficient ledger permission.",
    ),
    TransactionUnavailable: (
        503,
        "transaction_unavailable",
        "Reimbursement operation unavailable.",
    ),
}
run_operation = partial(run_in_session, error_map=ERRORS)
read_body = partial(
    read_json_body,
    max_bytes=32768,
    invalid=INVALID,
    too_large=(413, "request_body_too_large", "Reimbursement request too large."),
)
router = APIRouter(
    prefix="/api/v1/ledgers/{ledger_id}/reimbursements",
    tags=["reimbursements"],
    route_class=GuardedRoute,
)
Reader = Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))]
Writer = Annotated[LedgerAccess, Depends(require_ledger_role("editor"))]


def _query(request: Request, allowed: set[str]) -> dict[str, Any]:
    values: dict[str, Any] = query_values(
        request, allowed, invalid=INVALID, max_bytes=4096
    )
    for name in ("limit", "member_limit"):
        if name in values:
            if re.fullmatch(r"(?:[1-9][0-9]?|100)", values[name]) is None:
                raise ApiError(*INVALID)
            values[name] = int(values[name])
    return values


_GROUP_PARAMETERS = [
    {
        "name": "group_id",
        "in": "path",
        "required": True,
        "schema": {"type": "string", "format": "uuid"},
    }
]
_MEMBER_PARAMETERS = _GROUP_PARAMETERS + [
    {
        "name": "transaction_id",
        "in": "path",
        "required": True,
        "schema": {"type": "string", "format": "uuid"},
    }
]
_RESPONSES: dict[int | str, dict[str, Any]] = {
    status: {"description": description}
    for status, description in {
        401: "Authentication required.",
        403: "Insufficient permission.",
        404: "Not found.",
        409: "Incompatible state.",
        413: "Request too large.",
        415: "JSON required.",
        422: "Invalid reimbursement request.",
        503: "Unavailable.",
    }.items()
}


@router.post(
    "",
    dependencies=[Depends(limit_writes)],
    status_code=201,
    response_model=GroupDetail,
    responses=_RESPONSES,
    openapi_extra=request_schema(GroupCreate.model_json_schema()),
)
async def post_group(request: Request, access: Writer) -> Response:
    _query(request, set())
    data = parse_json_body(
        await read_body(request), GroupCreate.model_validate, invalid=INVALID
    )
    result = await run_operation(
        request,
        lambda session: service.create_group(access=access, session=session, data=data),
    )
    return json_response(
        result,
        status=201,
        headers={
            "Location": f"/api/v1/ledgers/{access.ledger_id}/reimbursements/{result.id}"
        },
    )


@router.get(
    "",
    response_model=GroupPage,
    responses=_RESPONSES,
    openapi_extra={
        "parameters": [
            {
                "name": "status",
                "in": "query",
                "schema": GroupListQuery.model_json_schema()["properties"]["status"],
            },
            {
                "name": "cursor",
                "in": "query",
                "schema": {"type": "string", "format": "uuid"},
            },
            {
                "name": "limit",
                "in": "query",
                "schema": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 100,
                    "default": 50,
                },
            },
        ]
    },
)
async def get_groups(request: Request, access: Reader) -> Response:
    try:
        query = GroupListQuery.model_validate(
            _query(request, {"status", "cursor", "limit"})
        )
    except ValueError:
        raise ApiError(*INVALID) from None
    result = await run_operation(
        request,
        lambda session: service.list_groups(
            access=access, session=session, query=query
        ),
    )
    return json_response(result)


@router.get(
    "/{group_id}",
    response_model=GroupDetail,
    responses=_RESPONSES,
    openapi_extra={
        "parameters": _GROUP_PARAMETERS
        + [
            {
                "name": "member_limit",
                "in": "query",
                "schema": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 100,
                    "default": 50,
                },
            },
            *(
                {
                    "name": name,
                    "in": "query",
                    "schema": {"type": "string", "format": "uuid"},
                }
                for name in ("expense_cursor", "payment_cursor")
            ),
        ]
    },
)
async def get_group(request: Request, access: Reader) -> Response:
    group_id = path_uuid(request.path_params["group_id"])
    try:
        query = MemberQuery.model_validate(
            _query(request, {"member_limit", "expense_cursor", "payment_cursor"})
        )
    except ValueError:
        raise ApiError(*INVALID) from None
    result = await run_operation(
        request,
        lambda session: service.get_group(
            access=access, session=session, group_id=group_id, query=query
        ),
    )
    return json_response(result)


@router.patch(
    "/{group_id}",
    dependencies=[Depends(limit_writes)],
    response_model=GroupDetail,
    responses=_RESPONSES,
    openapi_extra={
        **request_schema(GroupPatch.model_json_schema()),
        "parameters": _GROUP_PARAMETERS,
    },
)
async def patch_group(request: Request, access: Writer) -> Response:
    group_id = path_uuid(request.path_params["group_id"])
    _query(request, set())
    data = parse_json_body(
        await read_body(request), GroupPatch.model_validate, invalid=INVALID
    )
    result = await run_operation(
        request,
        lambda session: service.update_group(
            access=access, session=session, group_id=group_id, data=data
        ),
    )
    return json_response(result)


@router.delete(
    "/{group_id}",
    dependencies=[Depends(limit_writes)],
    status_code=204,
    responses=_RESPONSES,
    openapi_extra={"parameters": _GROUP_PARAMETERS},
)
async def delete_group(request: Request, access: Writer) -> Response:
    group_id = path_uuid(request.path_params["group_id"])
    _query(request, set())
    await read_empty_body(request, invalid=INVALID)
    await run_operation(
        request,
        lambda session: service.delete_group(
            access=access, session=session, group_id=group_id
        ),
    )
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.post(
    "/{group_id}/status",
    dependencies=[Depends(limit_writes)],
    response_model=GroupDetail,
    responses=_RESPONSES,
    openapi_extra={
        **request_schema(GroupStatusChange.model_json_schema()),
        "parameters": _GROUP_PARAMETERS,
    },
)
async def post_status(request: Request, access: Writer) -> Response:
    group_id = path_uuid(request.path_params["group_id"])
    _query(request, set())
    data = parse_json_body(
        await read_body(request), GroupStatusChange.model_validate, invalid=INVALID
    )
    result = await run_operation(
        request,
        lambda session: service.change_status(
            access=access, session=session, group_id=group_id, data=data
        ),
    )
    return json_response(result)


@router.put(
    "/{group_id}/expenses/{transaction_id}",
    dependencies=[Depends(limit_writes)],
    response_model=GroupDetail,
    responses=_RESPONSES,
    openapi_extra={
        **request_schema(ExpensePut.model_json_schema()),
        "parameters": _MEMBER_PARAMETERS,
    },
)
async def put_expense(request: Request, access: Writer) -> Response:
    group_id, transaction_id = (
        path_uuid(request.path_params["group_id"]),
        path_uuid(request.path_params["transaction_id"]),
    )
    _query(request, set())
    data = parse_json_body(
        await read_body(request), ExpensePut.model_validate, invalid=INVALID
    )
    result = await run_operation(
        request,
        lambda session: service.put_member(
            access=access,
            session=session,
            group_id=group_id,
            transaction_id=transaction_id,
            data=data,
        ),
    )
    return json_response(result)


@router.put(
    "/{group_id}/payments/{transaction_id}",
    dependencies=[Depends(limit_writes)],
    response_model=PaymentPutResult,
    responses=_RESPONSES,
    openapi_extra={
        **request_schema(PaymentPut.model_json_schema()),
        "parameters": _MEMBER_PARAMETERS,
    },
)
async def put_payment(request: Request, access: Writer) -> Response:
    group_id, transaction_id = (
        path_uuid(request.path_params["group_id"]),
        path_uuid(request.path_params["transaction_id"]),
    )
    _query(request, set())
    data = parse_json_body(
        await read_body(request), PaymentPut.model_validate, invalid=INVALID
    )
    result = await run_operation(
        request,
        lambda session: service.put_member(
            access=access,
            session=session,
            group_id=group_id,
            transaction_id=transaction_id,
            data=data,
        ),
    )
    return json_response(result)


@router.delete(
    "/{group_id}/expenses/{transaction_id}",
    dependencies=[Depends(limit_writes)],
    response_model=GroupDetail,
    responses=_RESPONSES,
    openapi_extra={"parameters": _MEMBER_PARAMETERS},
)
async def delete_expense(request: Request, access: Writer) -> Response:
    group_id, transaction_id = (
        path_uuid(request.path_params["group_id"]),
        path_uuid(request.path_params["transaction_id"]),
    )
    _query(request, set())
    await read_empty_body(request, invalid=INVALID)
    result = await run_operation(
        request,
        lambda session: service.delete_member(
            access=access,
            session=session,
            group_id=group_id,
            transaction_id=transaction_id,
            expense=True,
        ),
    )
    return json_response(result)


@router.delete(
    "/{group_id}/payments/{transaction_id}",
    dependencies=[Depends(limit_writes)],
    response_model=GroupDetail,
    responses=_RESPONSES,
    openapi_extra={"parameters": _MEMBER_PARAMETERS},
)
async def delete_payment(request: Request, access: Writer) -> Response:
    group_id, transaction_id = (
        path_uuid(request.path_params["group_id"]),
        path_uuid(request.path_params["transaction_id"]),
    )
    _query(request, set())
    await read_empty_body(request, invalid=INVALID)
    result = await run_operation(
        request,
        lambda session: service.delete_member(
            access=access,
            session=session,
            group_id=group_id,
            transaction_id=transaction_id,
            expense=False,
        ),
    )
    return json_response(result)

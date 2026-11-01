"""Membership is checked before parsing private merchant identifiers."""

from functools import partial
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import ValidationError

from app.auth.ledger import InsufficientLedgerRole, LedgerAccess
from app.auth.ledger_http import require_ledger_role
from app.http.errors import ApiError, ErrorMap
from app.http.inputs import UUID_PATTERN, path_uuid, query_values, read_empty_body
from app.http.rate_limits import limit_writes
from app.http.responses import json_response
from app.http.session import run_in_session
from app.merchants.contracts import (
    CategoryProfile,
    MappingPage,
    MappingQuery,
    MerchantPage,
    MerchantQuery,
)
from app.merchants.management import (
    MerchantUnavailable,
    category_profile,
    delete_mapping,
    list_mappings,
    list_merchants,
)
from app.merchants.stats import MerchantNotFound

router = APIRouter(prefix="/api/v1/ledgers/{ledger_id}", tags=["merchants"])
_INVALID = (422, "validation_error", "Invalid merchant request.")
_ERRORS: ErrorMap = {
    MerchantNotFound: (404, "not_found", "Not found."),
    MerchantUnavailable: (
        503,
        "merchant_unavailable",
        "Merchant operation unavailable.",
    ),
    InsufficientLedgerRole: (
        403,
        "insufficient_ledger_role",
        "Insufficient ledger permission.",
    ),
}
_run = partial(run_in_session, error_map=_ERRORS)


@router.get(
    "/merchant-item-mappings",
    response_model=MappingPage,
    openapi_extra={
        "parameters": [
            {"name": name, "in": "query", "schema": schema}
            for name, schema in MappingQuery.model_json_schema()["properties"].items()
        ]
    },
)
async def get_mappings(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))],
) -> Response:
    try:
        query = MappingQuery.model_validate(
            query_values(request, {"limit", "cursor", "merchant_id"}, invalid=_INVALID)
        )
    except ValidationError:
        raise ApiError(*_INVALID) from None
    return json_response(
        await _run(
            request,
            lambda session: list_mappings(session=session, access=access, query=query),
        )
    )


@router.delete(
    "/merchant-item-mappings/{mapping_id}",
    status_code=204,
    dependencies=[Depends(limit_writes)],
    openapi_extra={
        "parameters": [
            {
                "name": "mapping_id",
                "in": "path",
                "required": True,
                "schema": {
                    "type": "string",
                    "format": "uuid",
                    "pattern": "^" + UUID_PATTERN + "$",
                },
            }
        ]
    },
)
async def remove_mapping(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    mapping_id = path_uuid(request.path_params["mapping_id"])
    query_values(request, set(), invalid=_INVALID)
    await read_empty_body(request, invalid=_INVALID)
    await _run(
        request,
        lambda session: delete_mapping(
            session=session, access=access, mapping_id=mapping_id
        ),
    )
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.get(
    "/merchants",
    response_model=MerchantPage,
    openapi_extra={
        "parameters": [
            {"name": name, "in": "query", "schema": schema}
            for name, schema in MerchantQuery.model_json_schema()["properties"].items()
        ]
    },
)
async def get_merchants(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))],
) -> Response:
    try:
        query = MerchantQuery.model_validate(
            query_values(request, {"limit", "cursor", "query"}, invalid=_INVALID)
        )
    except ValidationError:
        raise ApiError(*_INVALID) from None
    return json_response(
        await _run(
            request,
            lambda session: list_merchants(session=session, access=access, query=query),
        )
    )


@router.get(
    "/merchants/{merchant_id}/category-profile",
    response_model=CategoryProfile,
    openapi_extra={
        "parameters": [
            {
                "name": "merchant_id",
                "in": "path",
                "required": True,
                "schema": {
                    "type": "string",
                    "format": "uuid",
                    "pattern": "^" + UUID_PATTERN + "$",
                },
            }
        ],
    },
)
async def get_category_profile(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))],
) -> Response:
    merchant_id = path_uuid(request.path_params["merchant_id"])
    query_values(request, set(), invalid=_INVALID)
    return json_response(
        await _run(
            request,
            lambda session: category_profile(
                session=session, access=access, merchant_id=merchant_id
            ),
        )
    )

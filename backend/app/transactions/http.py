"""Raw, post-authorization transaction transport. No publication before commit."""

import re
from functools import partial
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response

from app.auth.ledger import InsufficientLedgerRole, LedgerAccess, LedgerNotFound
from app.auth.ledger_http import require_ledger_role
from app.evidence.reads import EvidenceBundlePage
from app.evidence.state import EvidenceTransitionError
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
from app.proposals.service import ProposalNotFound, ProposalStateConflict
from app.suggestions.contracts import DismissSuggestion, Suggestions
from app.suggestions.service import dismiss_suggestion, list_suggestions
from app.transactions.allocations_contracts import (
    AllocationCategoryIneligible,
    AllocationCategoryNotFound,
    AllocationStateConflict,
    AllocationTotalMismatch,
    InvalidAllocationInput,
)
from app.transactions.contracts import (
    InvalidTransactionRequest,
    TransactionCreate,
    TransactionDetail,
    TransactionEvidenceLink,
    TransactionItemPatch,
    TransactionListQuery,
    TransactionListResponse,
    TransactionNotFound,
    TransactionPatch,
    TransactionPaymentMethodIneligible,
    TransactionPaymentMethodNotFound,
    TransactionRelationsConflict,
    TransactionStateConflict,
    TransactionUnavailable,
    TransactionVoided,
    parse_uuid,
)
from app.transactions.cursor import decode_cursor
from app.transactions.relation_contracts import (
    InvalidRelation,
    RefundLimitExceeded,
    RelationConflict,
    RelationCreate,
    RelationPage,
    RelationResponse,
)
from app.transactions.relations import create_relation, delete_relation, list_relations
from app.transactions.service import (
    change_transaction_evidence,
    create_transaction,
    delete_transaction_item,
    get_transaction,
    list_transaction_evidence,
    list_transactions,
    update_transaction,
    update_transaction_item,
    void_transaction,
)

MAX_TRANSACTION_BODY_BYTES = 65536
MAX_TRANSACTION_QUERY_BYTES = 8192


INVALID_TRANSACTION = (422, "validation_error", "Invalid transaction request.")
TRANSACTION_ERRORS: ErrorMap = {
    InvalidRelation: (422, "invalid_relation", "Invalid transaction relation."),
    RefundLimitExceeded: (
        422,
        "refund_limit_exceeded",
        "Refund total exceeds the original amount.",
    ),
    RelationConflict: (
        409,
        "relation_conflict",
        "Relation exists with a different amount.",
    ),
    TransactionRelationsConflict: (
        409,
        "transaction_relations_conflict",
        "Remove active relations before changing financial fields.",
    ),
    ProposalStateConflict: (
        409,
        "proposal_state_conflict",
        "Proposal state is incompatible.",
    ),
    EvidenceTransitionError: (
        409,
        "proposal_state_conflict",
        "Proposal state is incompatible.",
    ),
    **{
        kind: (404, "not_found", "Not found.")
        for kind in (
            TransactionNotFound,
            ProposalNotFound,
            LedgerNotFound,
            TransactionPaymentMethodNotFound,
            AllocationCategoryNotFound,
        )
    },
    InvalidTransactionRequest: INVALID_TRANSACTION,
    InvalidAllocationInput: INVALID_TRANSACTION,
    InsufficientLedgerRole: (
        403,
        "insufficient_ledger_role",
        "Insufficient ledger permission.",
    ),
    AllocationTotalMismatch: (
        422,
        "allocation_total_mismatch",
        "Allocations must equal the transaction amount.",
    ),
    AllocationCategoryIneligible: (
        422,
        "allocation_category_ineligible",
        "Category cannot be selected.",
    ),
    AllocationStateConflict: (
        409,
        "allocation_state_conflict",
        "Allocation state is incompatible.",
    ),
    TransactionPaymentMethodIneligible: (
        422,
        "payment_method_ineligible",
        "Payment method cannot be selected.",
    ),
    TransactionVoided: (
        409,
        "transaction_voided",
        "Voided transaction cannot be edited.",
    ),
    TransactionStateConflict: (
        409,
        "transaction_state_conflict",
        "Transaction state requires correction.",
    ),
    TransactionUnavailable: (
        503,
        "transaction_unavailable",
        "Transaction operation unavailable.",
    ),
}
read_transaction_body = partial(
    read_json_body,
    max_bytes=MAX_TRANSACTION_BODY_BYTES,
    invalid=INVALID_TRANSACTION,
    too_large=(413, "request_body_too_large", "Transaction request too large."),
)
run_transaction_operation = partial(run_in_session, error_map=TRANSACTION_ERRORS)

router = APIRouter(
    prefix="/api/v1/ledgers/{ledger_id}/transactions",
    tags=["transactions"],
    route_class=GuardedRoute,
)


def _query(
    request: Request, *, access: LedgerAccess, listing: bool
) -> TransactionListQuery:
    allowed = {
        "date_from",
        "date_to",
        "direction",
        "kind",
        "status",
        "category_id",
        "payment_method_id",
        "merchant_id",
        "merchant_q",
        "amount_min",
        "amount_max",
        "has_evidence",
        "reimbursement",
        "refund_linked",
        "limit",
        "cursor",
    }
    values: dict[str, Any] = query_values(
        request,
        allowed if listing else set(),
        invalid=INVALID_TRANSACTION,
        max_bytes=MAX_TRANSACTION_QUERY_BYTES,
        repeatable={"merchant_id", "category_id", "payment_method_id"}
        if listing
        else set(),
    )
    token = values.pop("cursor", None)
    result = None
    try:
        for field in ("merchant_id", "category_id", "payment_method_id"):
            if field in values:
                values[field] = tuple(request.query_params.getlist(field))
        for field in ("has_evidence", "refund_linked"):
            if field in values:
                if values[field] not in {"true", "false"}:
                    raise ValueError("Invalid transaction filter")
                values[field] = values[field] == "true"
        if "limit" in values:
            raw = values["limit"]
            if re.fullmatch(r"(?:[1-9][0-9]?|100)", raw) is None:
                raise ValueError("Invalid transaction limit")
            values["limit"] = int(raw)
        result = TransactionListQuery.model_validate(values)
        if token is not None:
            result = result.model_copy(
                update={
                    "cursor": decode_cursor(token=token, access=access, query=result)
                }
            )
    except (ValueError, TypeError, InvalidTransactionRequest):
        result = None
    if result is None:
        raise ApiError(*INVALID_TRANSACTION) from None
    return result


_RESPONSES: dict[int | str, dict[str, Any]] = {
    status: {"description": description}
    for status, description in {
        400: "Malformed authentication request.",
        401: "Authentication required or invalid.",
        403: "Insufficient ledger permission.",
        404: "Not found.",
        409: "Incompatible or voided transaction state.",
        413: "Transaction request too large.",
        415: "JSON content required.",
        422: "Invalid transaction request or allocations.",
        503: "Operation or verification unavailable.",
        500: "Internal error.",
    }.items()
}


_ITEM_PARAMETERS = [
    {
        "name": "transaction_id",
        "in": "path",
        "required": True,
        "schema": {
            "type": "string",
            "format": "uuid",
            "pattern": (
                r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
                r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
            ),
        },
    }
]
_QUERY_PARAMETERS = [
    {"name": name, "in": "query", "required": False, "schema": schema}
    for name, schema in {
        "date_from": {"type": "string", "format": "date"},
        "date_to": {"type": "string", "format": "date"},
        "direction": {"type": "string", "enum": ["inflow", "outflow"]},
        "kind": {
            "type": "string",
            "enum": [
                "purchase",
                "income",
                "refund",
                "reimbursement",
                "transfer",
                "adjustment",
            ],
        },
        "status": {
            "type": "string",
            "enum": ["all", "confirmed", "voided"],
            "default": "all",
        },
        **{
            name: {
                "type": "array",
                "items": {"type": "string", "format": "uuid"},
                "minItems": 1,
                "maxItems": 20,
            }
            for name in ("category_id", "payment_method_id", "merchant_id")
        },
        "merchant_q": {"type": "string", "minLength": 1, "maxLength": 255},
        "amount_min": {
            "type": "string",
            "pattern": r"^(?:0|[1-9][0-9]{0,14})(?:\.[0-9]{1,4})?$",
        },
        "amount_max": {
            "type": "string",
            "pattern": r"^(?:0|[1-9][0-9]{0,14})(?:\.[0-9]{1,4})?$",
        },
        "has_evidence": {"type": "boolean"},
        "refund_linked": {"type": "boolean"},
        "reimbursement": {
            "type": "string",
            "description": "any, none, group:<UUID>, or status:<group status>",
        },
        "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 50},
        "cursor": {
            "type": "string",
            "minLength": 1,
            "maxLength": 1024,
            "pattern": r"^[A-Za-z0-9_-]+$",
        },
    }.items()
]


@router.get(
    "",
    response_model=TransactionListResponse,
    responses=_RESPONSES,
    openapi_extra={"parameters": _QUERY_PARAMETERS},
)
async def get_transactions(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))],
) -> Response:
    query = _query(request, access=access, listing=True)
    result = await run_transaction_operation(
        request,
        lambda session: list_transactions(access=access, session=session, query=query),
    )
    return json_response(result)


@router.post(
    "",
    dependencies=[Depends(limit_writes)],
    status_code=201,
    response_model=TransactionDetail,
    responses=_RESPONSES,
    openapi_extra=request_schema(TransactionCreate.model_json_schema()),
)
async def post_transaction(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    _query(request, access=access, listing=False)
    data = parse_json_body(
        await read_transaction_body(request),
        TransactionCreate.model_validate,
        invalid=INVALID_TRANSACTION,
    )
    result = await run_transaction_operation(
        request,
        lambda session: create_transaction(access=access, session=session, data=data),
    )
    return json_response(
        result,
        status=201,
        headers={
            "Location": f"/api/v1/ledgers/{access.ledger_id}/transactions/{result.id}"
        },
    )


@router.get(
    "/{transaction_id}",
    response_model=TransactionDetail,
    responses=_RESPONSES,
    openapi_extra={"parameters": _ITEM_PARAMETERS},
)
async def get_transaction_detail(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))],
) -> Response:
    key = path_uuid(request.path_params["transaction_id"])
    _query(request, access=access, listing=False)
    result = await run_transaction_operation(
        request,
        lambda session: get_transaction(
            access=access, session=session, transaction_id=key
        ),
    )
    return json_response(result)


@router.patch(
    "/{transaction_id}",
    dependencies=[Depends(limit_writes)],
    response_model=TransactionDetail,
    responses=_RESPONSES,
    openapi_extra={
        **request_schema(TransactionPatch.model_json_schema()),
        "parameters": _ITEM_PARAMETERS,
    },
)
async def patch_transaction(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    key = path_uuid(request.path_params["transaction_id"])
    _query(request, access=access, listing=False)
    data = parse_json_body(
        await read_transaction_body(request),
        TransactionPatch.model_validate,
        invalid=INVALID_TRANSACTION,
    )
    result = await run_transaction_operation(
        request,
        lambda session: update_transaction(
            access=access, session=session, transaction_id=key, data=data
        ),
    )
    return json_response(result)


@router.post(
    "/{transaction_id}/void",
    dependencies=[Depends(limit_writes)],
    response_model=TransactionDetail,
    responses=_RESPONSES,
    openapi_extra={"parameters": _ITEM_PARAMETERS},
)
async def post_void_transaction(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    key = path_uuid(request.path_params["transaction_id"])
    _query(request, access=access, listing=False)
    await read_empty_body(request, invalid=INVALID_TRANSACTION)
    result = await run_transaction_operation(
        request,
        lambda session: void_transaction(
            access=access, session=session, transaction_id=key
        ),
    )
    return json_response(result)


def _evidence_query(request: Request) -> tuple[int, UUID | None, tuple[UUID, ...]]:
    values = query_values(
        request,
        {"limit", "cursor", "bundle_ids"},
        invalid=INVALID_TRANSACTION,
        max_bytes=MAX_TRANSACTION_QUERY_BYTES,
    )
    try:
        raw_limit = values.get("limit", "20")
        if re.fullmatch(r"(?:[1-9]|[1-4][0-9]|50)", raw_limit) is None:
            raise ValueError
        cursor = parse_uuid(values["cursor"]) if "cursor" in values else None
        ids = (
            tuple(parse_uuid(value) for value in values["bundle_ids"].split(","))
            if "bundle_ids" in values
            else ()
        )
        if len(ids) > 20 or len(ids) != len(set(ids)) or (ids and cursor):
            raise ValueError
        return int(raw_limit), cursor, ids
    except (ValueError, TypeError):
        pass
    raise ApiError(*INVALID_TRANSACTION) from None


@router.get(
    "/{transaction_id}/evidence",
    response_model=EvidenceBundlePage,
    responses=_RESPONSES,
    openapi_extra={
        "parameters": _ITEM_PARAMETERS
        + [
            {
                "name": "limit",
                "in": "query",
                "schema": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 50,
                    "default": 20,
                },
            },
            {
                "name": "cursor",
                "in": "query",
                "schema": {"type": "string", "format": "uuid"},
            },
            {
                "name": "bundle_ids",
                "in": "query",
                "schema": {"type": "string"},
                "description": (
                    "Up to 20 unique comma-separated bundle UUIDs; excludes cursor."
                ),
            },
        ]
    },
)
async def get_transaction_evidence(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))],
) -> Response:
    key = path_uuid(request.path_params["transaction_id"])
    limit, cursor, ids = _evidence_query(request)
    result = await run_transaction_operation(
        request,
        lambda session: list_transaction_evidence(
            access=access,
            session=session,
            transaction_id=key,
            limit=limit,
            cursor=cursor,
            bundle_ids=ids,
        ),
    )
    return json_response(result)


_EVIDENCE_PARAMETERS = _ITEM_PARAMETERS + [
    {
        "name": "bundle_id",
        "in": "path",
        "required": True,
        "schema": {"type": "string", "format": "uuid"},
    }
]


@router.put(
    "/{transaction_id}/evidence/{bundle_id}",
    dependencies=[Depends(limit_writes)],
    response_model=TransactionEvidenceLink,
    responses=_RESPONSES,
    openapi_extra={"parameters": _EVIDENCE_PARAMETERS},
)
async def put_transaction_evidence(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    key, bundle = (
        path_uuid(request.path_params["transaction_id"]),
        path_uuid(request.path_params["bundle_id"]),
    )
    _query(request, access=access, listing=False)
    await read_empty_body(request, invalid=INVALID_TRANSACTION)
    result = await run_transaction_operation(
        request,
        lambda session: change_transaction_evidence(
            access=access,
            session=session,
            transaction_id=key,
            bundle_id=bundle,
            attach=True,
        ),
    )
    return json_response(result)


@router.delete(
    "/{transaction_id}/evidence/{bundle_id}",
    dependencies=[Depends(limit_writes)],
    response_model=TransactionEvidenceLink,
    responses=_RESPONSES,
    openapi_extra={"parameters": _EVIDENCE_PARAMETERS},
)
async def delete_transaction_evidence(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    key, bundle = (
        path_uuid(request.path_params["transaction_id"]),
        path_uuid(request.path_params["bundle_id"]),
    )
    _query(request, access=access, listing=False)
    await read_empty_body(request, invalid=INVALID_TRANSACTION)
    result = await run_transaction_operation(
        request,
        lambda session: change_transaction_evidence(
            access=access,
            session=session,
            transaction_id=key,
            bundle_id=bundle,
            attach=False,
        ),
    )
    return json_response(result)


@router.patch(
    "/{transaction_id}/items/{item_id}",
    dependencies=[Depends(limit_writes)],
    response_model=TransactionDetail,
    responses=_RESPONSES,
    openapi_extra=request_schema(TransactionItemPatch.model_json_schema()),
)
async def patch_transaction_item(
    request: Request,
    transaction_id: str,
    item_id: str,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    target = path_uuid(transaction_id)
    item = path_uuid(item_id)
    _query(request, access=access, listing=False)
    data = parse_json_body(
        await read_transaction_body(request),
        TransactionItemPatch.model_validate,
        invalid=INVALID_TRANSACTION,
    )
    result = await run_transaction_operation(
        request,
        lambda session: update_transaction_item(
            session=session,
            access=access,
            transaction_id=target,
            item_id=item,
            data=data,
        ),
    )
    return json_response(result)


@router.delete(
    "/{transaction_id}/items/{item_id}",
    dependencies=[Depends(limit_writes)],
    response_model=TransactionDetail,
    responses=_RESPONSES,
)
async def delete_item(
    request: Request,
    transaction_id: str,
    item_id: str,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    target = path_uuid(transaction_id)
    item = path_uuid(item_id)
    _query(request, access=access, listing=False)
    await read_empty_body(request, invalid=INVALID_TRANSACTION)
    result = await run_transaction_operation(
        request,
        lambda session: delete_transaction_item(
            session=session,
            access=access,
            transaction_id=target,
            item_id=item,
        ),
    )
    return json_response(result)


_RELATION_PARAMETERS = _ITEM_PARAMETERS + [
    {
        "name": "relation_id",
        "in": "path",
        "required": True,
        "schema": {"type": "string", "format": "uuid"},
    }
]


@router.post(
    "/{transaction_id}/relations",
    dependencies=[Depends(limit_writes)],
    status_code=201,
    response_model=RelationResponse,
    responses={
        **_RESPONSES,
        200: {"description": "Existing identical relation.", "model": RelationResponse},
    },
    openapi_extra={
        **request_schema(RelationCreate.model_json_schema()),
        "parameters": _ITEM_PARAMETERS,
    },
)
async def post_transaction_relation(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    key = path_uuid(request.path_params["transaction_id"])
    _query(request, access=access, listing=False)
    data = parse_json_body(
        await read_transaction_body(request),
        RelationCreate.model_validate,
        invalid=INVALID_TRANSACTION,
    )
    result, created = await run_transaction_operation(
        request,
        lambda session: create_relation(
            access=access, session=session, transaction_id=key, data=data
        ),
    )
    return json_response(result, status=201 if created else 200)


@router.get(
    "/{transaction_id}/relations",
    response_model=RelationPage,
    responses=_RESPONSES,
    openapi_extra={
        "parameters": _ITEM_PARAMETERS
        + [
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
            {
                "name": "cursor",
                "in": "query",
                "schema": {"type": "string", "format": "uuid"},
            },
            {
                "name": "active",
                "in": "query",
                "schema": {"type": "boolean", "default": True},
                "description": (
                    "true excludes links with either endpoint voided; "
                    "false includes all links."
                ),
            },
        ]
    },
)
async def get_transaction_relations(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))],
) -> Response:
    key = path_uuid(request.path_params["transaction_id"])
    values = query_values(
        request,
        {"limit", "cursor", "active"},
        invalid=INVALID_TRANSACTION,
        max_bytes=MAX_TRANSACTION_QUERY_BYTES,
    )
    raw_limit = values.get("limit", "50")
    active = values.get("active", "true")
    if re.fullmatch(r"(?:[1-9][0-9]?|100)", raw_limit) is None or active not in {
        "true",
        "false",
    }:
        raise ApiError(*INVALID_TRANSACTION)
    try:
        cursor = parse_uuid(values["cursor"]) if "cursor" in values else None
    except ValueError:
        raise ApiError(*INVALID_TRANSACTION) from None
    result = await run_transaction_operation(
        request,
        lambda session: list_relations(
            access=access,
            session=session,
            transaction_id=key,
            limit=int(raw_limit),
            cursor=cursor,
            active=active == "true",
        ),
    )
    return json_response(result)


@router.delete(
    "/{transaction_id}/relations/{relation_id}",
    dependencies=[Depends(limit_writes)],
    status_code=204,
    responses=_RESPONSES,
    openapi_extra={"parameters": _RELATION_PARAMETERS},
)
async def delete_transaction_relation(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    key = path_uuid(request.path_params["transaction_id"])
    relation_id = path_uuid(request.path_params["relation_id"])
    _query(request, access=access, listing=False)
    await read_empty_body(request, invalid=INVALID_TRANSACTION)
    await run_transaction_operation(
        request,
        lambda session: delete_relation(
            access=access,
            session=session,
            transaction_id=key,
            relation_id=relation_id,
        ),
    )
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.get(
    "/{transaction_id}/suggestions",
    response_model=Suggestions,
    responses=_RESPONSES,
    openapi_extra={"parameters": _ITEM_PARAMETERS},
)
async def get_transaction_suggestions(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))],
) -> Response:
    key = path_uuid(request.path_params["transaction_id"])
    _query(request, access=access, listing=False)
    result = await run_transaction_operation(
        request,
        lambda session: list_suggestions(
            access=access, session=session, transaction_id=key
        ),
    )
    return json_response(result)


@router.post(
    "/{transaction_id}/suggestions/dismiss",
    dependencies=[Depends(limit_writes)],
    status_code=204,
    responses=_RESPONSES,
    openapi_extra={
        **request_schema(DismissSuggestion.model_json_schema()),
        "parameters": _ITEM_PARAMETERS,
    },
)
async def post_dismiss_suggestion(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    key = path_uuid(request.path_params["transaction_id"])
    _query(request, access=access, listing=False)
    data = parse_json_body(
        await read_transaction_body(request),
        DismissSuggestion.model_validate,
        invalid=INVALID_TRANSACTION,
    )
    await run_transaction_operation(
        request,
        lambda session: dismiss_suggestion(
            access=access, session=session, transaction_id=key, data=data
        ),
    )
    return Response(status_code=204, headers={"Cache-Control": "no-store"})

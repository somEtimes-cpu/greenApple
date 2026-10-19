"""Raw, post-authorization transaction transport. No publication before commit."""

import json
import re
from collections.abc import Callable, Coroutine
from typing import Annotated, Any, cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from fastapi.routing import APIRoute
from sqlalchemy import Engine
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from app.allocation_contracts import (
    AllocationCategoryIneligible,
    AllocationCategoryNotFound,
    AllocationStateConflict,
    AllocationTotalMismatch,
    InvalidAllocationInput,
)
from app.auth.ledger import InsufficientLedgerRole, LedgerAccess, LedgerNotFound
from app.auth.ledger_http import require_ledger_role
from app.evidence_reads import EvidenceBundlePage
from app.evidence_state import EvidenceTransitionError
from app.proposal_service import ProposalNotFound, ProposalStateConflict
from app.transaction_contracts import (
    InvalidTransactionRequest,
    TransactionCreate,
    TransactionDetail,
    TransactionEvidenceLink,
    TransactionListQuery,
    TransactionListResponse,
    TransactionNotFound,
    TransactionPatch,
    TransactionPaymentMethodIneligible,
    TransactionPaymentMethodNotFound,
    TransactionStateConflict,
    TransactionUnavailable,
    TransactionVoided,
    parse_uuid,
)
from app.transaction_cursor import decode_cursor
from app.transaction_service import (
    change_transaction_evidence,
    create_transaction,
    get_transaction,
    list_transaction_evidence,
    list_transactions,
    update_transaction,
    void_transaction,
)

MAX_TRANSACTION_BODY_BYTES = 65536
MAX_TRANSACTION_QUERY_BYTES = 4096


class TransactionHTTPError(HTTPException):
    """Fixed, payload-free transport errors for this resource only."""


def transaction_failure(status: int, code: str, message: str) -> TransactionHTTPError:
    return TransactionHTTPError(
        status_code=status,
        detail={"error": {"code": code, "message": message, "details": {}}},
        headers={"Retry-After": "1"} if status == 503 else None,
    )


def _invalid() -> TransactionHTTPError:
    return transaction_failure(422, "validation_error", "Invalid transaction request.")


class TransactionRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original = super().get_route_handler()

        async def guarded(request: Request) -> Response:
            try:
                return await original(request)
            except (HTTPException, ClientDisconnect):
                raise
            except Exception:
                pass
            # Includes unexpected parsing/publication defects. Never retry or
            # compensate for an aggregate whose commit was already acknowledged.
            raise transaction_failure(
                500, "internal_error", "Internal error."
            ) from None

        return guarded


router = APIRouter(
    prefix="/api/v1/ledgers/{ledger_id}/transactions",
    tags=["transactions"],
    route_class=TransactionRoute,
)


def _item_id(request: Request) -> UUID:
    result = None
    try:
        result = parse_uuid(request.path_params["transaction_id"])
    except (ValueError, TypeError):
        pass
    if result is None:
        raise transaction_failure(404, "not_found", "Not found.") from None
    return result


def _query(
    request: Request, *, access: LedgerAccess, listing: bool
) -> TransactionListQuery:
    if len(request.scope.get("query_string", b"")) > MAX_TRANSACTION_QUERY_BYTES:
        raise _invalid()
    entries = request.query_params.multi_items()
    allowed = {
        "date_from",
        "date_to",
        "direction",
        "kind",
        "status",
        "category_id",
        "payment_method_id",
        "limit",
        "cursor",
    }
    if (
        (entries and not listing)
        or len({name for name, _ in entries}) != len(entries)
        or any(name not in allowed for name, _ in entries)
    ):
        raise _invalid()
    values: dict[str, Any] = dict(entries)
    token = values.pop("cursor", None)
    result = None
    try:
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
        raise _invalid() from None
    return result


async def read_transaction_body(request: Request) -> bytes:
    media, encoding = (
        request.headers.getlist("content-type"),
        request.headers.getlist("content-encoding"),
    )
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
        raise transaction_failure(
            415, "unsupported_media_type", "JSON content required."
        )
    lengths = request.headers.getlist("content-length")
    if len(lengths) > 1:
        raise _invalid()
    if lengths:
        # Bound the original text BEFORE regex/int conversion. HTTP metadata is
        # only an early rejection hint, never authority for streamed body size.
        declared = lengths[0]
        if not 1 <= len(declared) <= 20 or re.fullmatch(r"[0-9]+", declared) is None:
            raise _invalid()
        if int(declared) > MAX_TRANSACTION_BODY_BYTES:
            raise transaction_failure(
                413, "request_body_too_large", "Transaction request too large."
            )
    body = bytearray()
    async for chunk in request.stream():
        if len(chunk) > MAX_TRANSACTION_BODY_BYTES - len(body):
            raise transaction_failure(
                413, "request_body_too_large", "Transaction request too large."
            )
        body.extend(chunk)
    return bytes(body)


async def read_empty_body(request: Request) -> None:
    async for chunk in request.stream():
        if chunk:
            raise _invalid()


def _pairs(entries: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for name, value in entries:
        if name in result:
            raise ValueError("Duplicate transaction field")
        result[name] = value
    return result


def _no_number(raw: str) -> Any:
    raise ValueError("Transaction numeric tokens are not accepted")


def parse_transaction_body[T: TransactionCreate | TransactionPatch](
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
            raise ValueError("Transaction object required")
        result = model.model_validate(values)
    except (ValueError, TypeError, RecursionError, OverflowError):
        pass
    if result is None:
        raise _invalid() from None
    return cast(T, result)


def transaction_service_failure(error: Exception) -> TransactionHTTPError:
    if isinstance(error, (ProposalStateConflict, EvidenceTransitionError)):
        return transaction_failure(
            409, "proposal_state_conflict", "Proposal state is incompatible."
        )
    if isinstance(
        error,
        (
            TransactionNotFound,
            ProposalNotFound,
            LedgerNotFound,
            TransactionPaymentMethodNotFound,
            AllocationCategoryNotFound,
        ),
    ):
        return transaction_failure(404, "not_found", "Not found.")
    if isinstance(error, (InvalidTransactionRequest, InvalidAllocationInput)):
        return _invalid()
    mapping: tuple[tuple[type[Exception], int, str, str], ...] = (
        (
            InsufficientLedgerRole,
            403,
            "insufficient_ledger_role",
            "Insufficient ledger permission.",
        ),
        (
            AllocationTotalMismatch,
            422,
            "allocation_total_mismatch",
            "Allocations must equal the transaction amount.",
        ),
        (
            AllocationCategoryIneligible,
            422,
            "allocation_category_ineligible",
            "Category cannot be selected.",
        ),
        (
            AllocationStateConflict,
            409,
            "allocation_state_conflict",
            "Allocation state is incompatible.",
        ),
        (
            TransactionPaymentMethodIneligible,
            422,
            "payment_method_ineligible",
            "Payment method cannot be selected.",
        ),
        (
            TransactionVoided,
            409,
            "transaction_voided",
            "Voided transaction cannot be edited.",
        ),
        (
            TransactionStateConflict,
            409,
            "transaction_state_conflict",
            "Transaction state requires correction.",
        ),
        (
            TransactionUnavailable,
            503,
            "transaction_unavailable",
            "Transaction operation unavailable.",
        ),
    )
    for kind, status, code, message in mapping:
        if isinstance(error, kind):
            return transaction_failure(status, code, message)
    return transaction_failure(500, "internal_error", "Internal error.")


async def run_transaction_operation[T](
    request: Request, operation: Callable[[Session], T]
) -> T:
    def worker() -> T:
        with Session(cast(Engine, request.app.state.provisioning_engine)) as session:
            return operation(session)

    # CancelledError/other BaseException control flow deliberately propagates.
    try:
        return await run_in_threadpool(worker)
    except Exception as error:
        failure = transaction_service_failure(error)
    # Both the resource owner and worker have unwound before public mapping.
    raise failure from None


async def transaction_error_response(request: Request, exc: Exception) -> JSONResponse:
    error = cast(TransactionHTTPError, exc)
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
        409: "Incompatible or voided transaction state.",
        413: "Transaction request too large.",
        415: "JSON content required.",
        422: "Invalid transaction request or allocations.",
        503: "Operation or verification unavailable.",
        500: "Internal error.",
    }.items()
}


def transaction_request_schema(
    model: type[TransactionCreate] | type[TransactionPatch],
) -> dict[str, Any]:
    schema = model.model_json_schema()
    definitions = schema.pop("$defs", {})

    def inline(value: Any) -> Any:
        if isinstance(value, list):
            return [inline(item) for item in value]
        if isinstance(value, dict):
            if "$ref" in value:
                return inline(definitions[value["$ref"].removeprefix("#/$defs/")])
            return {key: inline(item) for key, item in value.items()}
        return value

    return {
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": inline(schema)}},
        }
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
        "category_id": {"type": "string", "format": "uuid"},
        "payment_method_id": {"type": "string", "format": "uuid"},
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
    body = await run_transaction_operation(
        request,
        lambda session: list_transactions(access=access, session=session, query=query),
    )
    return Response(
        body, media_type="application/json", headers={"Cache-Control": "no-store"}
    )


@router.post(
    "",
    status_code=201,
    response_model=TransactionDetail,
    responses=_RESPONSES,
    openapi_extra=transaction_request_schema(TransactionCreate),
)
async def post_transaction(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    _query(request, access=access, listing=False)
    data = parse_transaction_body(
        await read_transaction_body(request), TransactionCreate
    )
    result = await run_transaction_operation(
        request,
        lambda session: create_transaction(access=access, session=session, data=data),
    )
    return Response(
        result.body,
        status_code=201,
        media_type="application/json",
        headers={
            "Cache-Control": "no-store",
            "Location": (
                f"/api/v1/ledgers/{access.ledger_id}/transactions/"
                f"{result.transaction_id}"
            ),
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
    key = _item_id(request)
    _query(request, access=access, listing=False)
    body = await run_transaction_operation(
        request,
        lambda session: get_transaction(
            access=access, session=session, transaction_id=key
        ),
    )
    return Response(
        body, media_type="application/json", headers={"Cache-Control": "no-store"}
    )


@router.patch(
    "/{transaction_id}",
    response_model=TransactionDetail,
    responses=_RESPONSES,
    openapi_extra={
        **transaction_request_schema(TransactionPatch),
        "parameters": _ITEM_PARAMETERS,
    },
)
async def patch_transaction(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    key = _item_id(request)
    _query(request, access=access, listing=False)
    data = parse_transaction_body(
        await read_transaction_body(request), TransactionPatch
    )
    body = await run_transaction_operation(
        request,
        lambda session: update_transaction(
            access=access, session=session, transaction_id=key, data=data
        ),
    )
    return Response(
        body, media_type="application/json", headers={"Cache-Control": "no-store"}
    )


@router.post(
    "/{transaction_id}/void",
    response_model=TransactionDetail,
    responses=_RESPONSES,
    openapi_extra={"parameters": _ITEM_PARAMETERS},
)
async def post_void_transaction(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    key = _item_id(request)
    _query(request, access=access, listing=False)
    await read_empty_body(request)
    body = await run_transaction_operation(
        request,
        lambda session: void_transaction(
            access=access, session=session, transaction_id=key
        ),
    )
    return Response(
        body, media_type="application/json", headers={"Cache-Control": "no-store"}
    )


def _evidence_query(request: Request) -> tuple[int, UUID | None, tuple[UUID, ...]]:
    if len(request.scope.get("query_string", b"")) > MAX_TRANSACTION_QUERY_BYTES:
        raise _invalid()
    entries = request.query_params.multi_items()
    if len(dict(entries)) != len(entries) or any(
        name not in {"limit", "cursor", "bundle_ids"} for name, _ in entries
    ):
        raise _invalid()
    values = dict(entries)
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
    raise _invalid() from None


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
    key = _item_id(request)
    limit, cursor, ids = _evidence_query(request)
    body = await run_transaction_operation(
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
    return Response(
        body, media_type="application/json", headers={"Cache-Control": "no-store"}
    )


def _bundle_id(request: Request) -> UUID:
    try:
        return parse_uuid(request.path_params["bundle_id"])
    except (ValueError, TypeError):
        pass
    raise transaction_failure(404, "not_found", "Not found.") from None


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
    response_model=TransactionEvidenceLink,
    responses=_RESPONSES,
    openapi_extra={"parameters": _EVIDENCE_PARAMETERS},
)
async def put_transaction_evidence(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    key, bundle = _item_id(request), _bundle_id(request)
    _query(request, access=access, listing=False)
    await read_empty_body(request)
    body = await run_transaction_operation(
        request,
        lambda session: change_transaction_evidence(
            access=access,
            session=session,
            transaction_id=key,
            bundle_id=bundle,
            attach=True,
        ),
    )
    return Response(
        body, media_type="application/json", headers={"Cache-Control": "no-store"}
    )


@router.delete(
    "/{transaction_id}/evidence/{bundle_id}",
    response_model=TransactionEvidenceLink,
    responses=_RESPONSES,
    openapi_extra={"parameters": _EVIDENCE_PARAMETERS},
)
async def delete_transaction_evidence(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    key, bundle = _item_id(request), _bundle_id(request)
    _query(request, access=access, listing=False)
    await read_empty_body(request)
    body = await run_transaction_operation(
        request,
        lambda session: change_transaction_evidence(
            access=access,
            session=session,
            transaction_id=key,
            bundle_id=bundle,
            attach=False,
        ),
    )
    return Response(
        body, media_type="application/json", headers={"Cache-Control": "no-store"}
    )

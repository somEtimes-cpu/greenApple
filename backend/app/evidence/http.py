"""Post-authorization upload transport with fixed, payload-free error envelopes."""

import asyncio
import logging
from typing import Annotated, Literal, cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import Engine
from starlette.formparsers import MultiPartException
from starlette.requests import ClientDisconnect

from app.auth.ledger import InsufficientLedgerRole, LedgerAccess, LedgerNotFound
from app.auth.ledger_http import require_ledger_role
from app.evidence import processing as evidence_processing
from app.evidence.cleanup import purge_after_commit
from app.evidence.contracts import (
    EvidenceBundleBusy,
    EvidenceDeletionUnavailable,
    EvidenceReorder,
    EvidenceReorderError,
    EvidenceUploadError,
    UploadedEvidenceBundle,
)
from app.evidence.deletion import delete_evidence_bundle_for_ledger
from app.evidence.multipart import (
    EvidenceMultipartParser,
    check_multipart_headers,
    prepare_evidence_form,
)
from app.evidence.processing import (
    EvidenceProcessingResult,
    EvidenceProcessingUnavailable,
    request_evidence_processing,
)
from app.evidence.reads import (
    EvidenceBundlePage,
    EvidenceBundleView,
    EvidenceInboxCounts,
    EvidenceInboxState,
    EvidenceItemsView,
    EvidenceReviewCount,
    get_evidence_bundle_view_for_ledger,
    get_evidence_content_for_ledger,
    get_evidence_inbox_counts_for_ledger,
    get_evidence_items_for_ledger,
    get_evidence_review_count_for_ledger,
    list_evidence_bundles_for_ledger,
)
from app.evidence.reorder import reorder_evidence_files_for_ledger
from app.evidence.service import EvidenceNotFound
from app.evidence.state import EvidenceTransitionError
from app.evidence.upload import upload_evidence_bundle
from app.http.errors import ApiError, ErrorMap, GuardedRoute
from app.http.inputs import (
    no_query,
    parse_model_json,
    path_uuid,
    query_values,
    read_body,
)
from app.http.rate_limits import limit_processing, limit_uploads, limit_writes
from app.http.responses import json_response
from app.http.schemas import request_schema
from app.http.session import run_in_session
from app.storage import MAX_OBJECT_BYTES, EvidenceObjectNotFound, EvidenceStorage

logger = logging.getLogger(__name__)

_ERRORS = {
    "validation_error": (422, "validation_error", "Invalid evidence upload request."),
    "evidence_file_too_large": (
        413,
        "evidence_file_too_large",
        "Evidence file exceeds size limit.",
    ),
    "evidence_bundle_too_large": (
        413,
        "evidence_bundle_too_large",
        "Evidence bundle exceeds size limit.",
    ),
    "evidence_file_count_exceeded": (
        413,
        "evidence_file_count_exceeded",
        "Evidence file count exceeds limit.",
    ),
    "request_body_too_large": (
        413,
        "request_body_too_large",
        "Evidence upload request too large.",
    ),
    "unsupported_media_type": (
        415,
        "unsupported_media_type",
        "Multipart content required.",
    ),
    "unsupported_evidence_type": (
        415,
        "unsupported_evidence_type",
        "Unsupported evidence media type.",
    ),
    "invalid_evidence_file": (
        422,
        "invalid_evidence_file",
        "Evidence file cannot be validated.",
    ),
    "duplicate_evidence_file": (
        409,
        "duplicate_evidence_file",
        "Duplicate evidence file in bundle.",
    ),
    "evidence_upload_unavailable": (
        503,
        "evidence_upload_unavailable",
        "Evidence upload unavailable.",
    ),
    "evidence_unavailable": (503, "evidence_unavailable", "Evidence unavailable."),
    "evidence_processing_unavailable": (
        503,
        "evidence_processing_unavailable",
        "Evidence processing unavailable.",
    ),
    "evidence_transition_conflict": (
        409,
        "evidence_transition_conflict",
        "Evidence processing changed. Try again.",
    ),
    "evidence_bundle_not_reorderable": (
        409,
        "evidence_bundle_not_reorderable",
        "Evidence can no longer be reordered.",
    ),
    "evidence_bundle_busy": (
        409,
        "evidence_bundle_busy",
        "This receipt is being read. Try again when it finishes.",
    ),
    "evidence_deletion_unavailable": (
        503,
        "evidence_deletion_unavailable",
        "Receipt deletion unavailable.",
    ),
    "not_found": (404, "not_found", "Not found."),
    "insufficient_ledger_role": (
        403,
        "insufficient_ledger_role",
        "Insufficient ledger permission.",
    ),
    "internal_error": (500, "internal_error", "Internal error."),
}


_INVALID = _ERRORS["validation_error"]
_ERROR_MAP: ErrorMap = {
    HTTPException: None,
    ClientDisconnect: None,
    **{
        kind: lambda error: _ERRORS[error.code]
        for kind in (
            EvidenceUploadError,
            EvidenceReorderError,
            EvidenceTransitionError,
            EvidenceProcessingUnavailable,
            EvidenceBundleBusy,
            EvidenceDeletionUnavailable,
        )
    },
    **{
        kind: _ERRORS["not_found"]
        for kind in (EvidenceNotFound, EvidenceObjectNotFound, LedgerNotFound)
    },
    InsufficientLedgerRole: _ERRORS["insufficient_ledger_role"],
}


class _EvidenceRoute(GuardedRoute):
    error_map = _ERROR_MAP


router = APIRouter(
    prefix="/api/v1/ledgers/{ledger_id}/evidence",
    tags=["evidence"],
    route_class=_EvidenceRoute,
)


@router.post(
    "/bundles",
    dependencies=[Depends(limit_uploads)],
    status_code=201,
    response_model=UploadedEvidenceBundle,
    responses={
        status: {"description": "Evidence upload error."}
        for status in (400, 401, 403, 404, 409, 413, 415, 422, 500, 503)
    },
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["files"],
                        "additionalProperties": False,
                        "properties": {
                            "files": {
                                "type": "array",
                                "minItems": 1,
                                "maxItems": 20,
                                "items": {"type": "string", "format": "binary"},
                            },
                            "source_type": {"type": "string", "default": "other"},
                            "title": {"type": "string", "maxLength": 255},
                        },
                    }
                },
            },
        }
    },
)
async def post_evidence_bundle(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    no_query(request, invalid=_INVALID)
    storage = cast(EvidenceStorage | None, request.app.state.evidence_storage)
    if storage is None:
        raise EvidenceUploadError("evidence_upload_unavailable")
    limits = request.app.state.evidence_upload_limits
    check_multipart_headers(request, limits)
    parser = EvidenceMultipartParser(request, limits)
    try:
        try:
            _, metadata, files = await prepare_evidence_form(parser)
        except (MultiPartException, ValueError, KeyError):
            raise EvidenceUploadError("validation_error") from None
        try:
            uploaded = await upload_evidence_bundle(
                engine=cast(Engine, request.app.state.provisioning_engine),
                storage=storage,
                access=access,
                metadata=metadata,
                files=files,
            )
        except LedgerNotFound:
            raise EvidenceUploadError("not_found") from None
        except InsufficientLedgerRole:
            raise EvidenceUploadError("insufficient_ledger_role") from None
        except Exception as error:
            logger.warning(
                '{"event":"evidence_upload_failed","error":"%s","sqlstate":"%s"}',
                type(error).__qualname__,
                getattr(getattr(error, "orig", None), "sqlstate", None),
            )
            raise EvidenceUploadError("evidence_upload_unavailable") from None
        try:
            await asyncio.to_thread(
                request_evidence_processing,
                engine=cast(Engine, request.app.state.provisioning_engine),
                access=access,
                bundle_id=uploaded.id,
            )
        except Exception:
            logger.warning(
                '{"event":"evidence_enqueue_failed","bundle_id":"%s"}', uploaded.id
            )
    finally:
        parser.close_spools()
    return json_response(uploaded, status=201)


@router.post(
    "/bundles/{bundle_id}/process",
    response_model=EvidenceProcessingResult,
    dependencies=[Depends(limit_processing)],
)
def process_bundle(
    request: Request,
    bundle_id: str,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    query_values(request, set(), invalid=_INVALID)
    if (
        request.headers.get("content-length", "0") != "0"
        or "transfer-encoding" in request.headers
    ):
        raise EvidenceUploadError("validation_error")
    result = evidence_processing.request_evidence_processing(
        engine=cast(Engine, request.app.state.provisioning_engine),
        access=access,
        bundle_id=path_uuid(bundle_id, canonical=False),
    )
    return json_response(result, status=200 if result.complete else 202)


@router.get("/review-count", response_model=EvidenceReviewCount)
async def get_review_count(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))],
) -> Response:
    query_values(request, set(), invalid=_INVALID)
    result = await run_in_session(
        request,
        lambda session: get_evidence_review_count_for_ledger(
            session=session, access=access
        ),
        _ERROR_MAP,
    )
    return json_response(result)


@router.get("/bundles", response_model=EvidenceBundlePage)
async def get_bundles(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))],
) -> Response:
    values = query_values(request, {"limit", "cursor", "state"}, invalid=_INVALID)
    try:
        state = EvidenceInboxState(values["state"]) if "state" in values else None
        raw = values.get("limit", "20")
        if len(raw) > 2 or not raw.isascii() or not raw.isdigit():
            raise ValueError
        limit = int(raw)
        cursor = UUID(values["cursor"]) if "cursor" in values else None
        if not 1 <= limit <= 50 or ("cursor" in values and len(values["cursor"]) != 36):
            raise ValueError
    except ValueError:
        raise EvidenceUploadError("validation_error") from None
    result = await run_in_session(
        request,
        lambda session: list_evidence_bundles_for_ledger(
            session=session, access=access, limit=limit, cursor=cursor, state=state
        ),
        _ERROR_MAP,
    )
    return json_response(result)


@router.get("/bundles/counts", response_model=EvidenceInboxCounts)
async def get_bundle_counts(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))],
) -> Response:
    query_values(request, set(), invalid=_INVALID)
    result = await run_in_session(
        request,
        lambda session: get_evidence_inbox_counts_for_ledger(
            session=session, access=access
        ),
        _ERROR_MAP,
    )
    return json_response(result)


@router.get("/bundles/{bundle_id}", response_model=EvidenceBundleView)
async def get_bundle(
    request: Request,
    bundle_id: str,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))],
) -> Response:
    values = query_values(request, {"after_file_order"}, invalid=_INVALID)
    raw = values.get("after_file_order", "-1")
    try:
        if raw != "-1" and (len(raw) > 10 or not raw.isascii() or not raw.isdigit()):
            raise ValueError
        after = int(raw)
        if not -1 <= after <= 2147483647:
            raise ValueError
    except ValueError:
        raise EvidenceUploadError("validation_error") from None
    result = await run_in_session(
        request,
        lambda session: get_evidence_bundle_view_for_ledger(
            session=session,
            access=access,
            bundle_id=path_uuid(bundle_id, canonical=False),
            after_file_order=after,
        ),
        _ERROR_MAP,
    )
    return json_response(result)


@router.get("/bundles/{bundle_id}/items", response_model=EvidenceItemsView)
async def get_bundle_items(
    request: Request,
    bundle_id: str,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))],
) -> Response:
    query_values(request, set(), invalid=_INVALID)
    result = await run_in_session(
        request,
        lambda session: get_evidence_items_for_ledger(
            session=session,
            access=access,
            bundle_id=path_uuid(bundle_id, canonical=False),
        ),
        _ERROR_MAP,
    )
    return json_response(result)


@router.delete(
    "/bundles/{bundle_id}",
    dependencies=[Depends(limit_writes)],
    status_code=204,
)
async def delete_bundle(
    request: Request,
    bundle_id: str,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    no_query(request, invalid=_INVALID)
    target = path_uuid(bundle_id, canonical=False)
    await run_in_session(
        request,
        lambda session: delete_evidence_bundle_for_ledger(
            session=session, access=access, bundle_id=target
        ),
        _ERROR_MAP,
    )
    await purge_after_commit(request, [access.ledger_id])
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.put(
    "/bundles/{bundle_id}/order",
    dependencies=[Depends(limit_writes)],
    response_model=EvidenceBundleView,
    openapi_extra=request_schema(EvidenceReorder.model_json_schema()),
)
async def reorder_bundle(
    request: Request,
    bundle_id: str,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> Response:
    query_values(request, set(), invalid=_INVALID)
    target = path_uuid(bundle_id, canonical=False)
    if (
        request.headers.get("content-type", "").split(";")[0].strip().lower()
        != "application/json"
    ):
        raise ApiError(*_ERRORS["validation_error"])
    body = await read_body(
        request, max_bytes=65536, too_large=_ERRORS["request_body_too_large"]
    )
    data = parse_model_json(body, EvidenceReorder, invalid=_INVALID)
    result = await run_in_session(
        request,
        lambda session: reorder_evidence_files_for_ledger(
            session=session, access=access, bundle_id=target, data=data
        ),
        _ERROR_MAP,
    )
    return json_response(result)


@router.get("/files/{file_id}/download")
async def download_file(
    request: Request,
    file_id: str,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))],
) -> StreamingResponse:
    values = query_values(request, {"variant"}, invalid=_INVALID)
    variant = values.get("variant", "archival")
    if variant not in {"thumbnail", "archival"}:
        raise EvidenceUploadError("validation_error")
    target = path_uuid(file_id, canonical=False)

    content = await run_in_session(
        request,
        lambda session: get_evidence_content_for_ledger(
            session=session,
            access=access,
            file_id=target,
            variant=cast(Literal["thumbnail", "archival"], variant),
        ),
        _ERROR_MAP,
    )
    storage = cast(EvidenceStorage | None, request.app.state.evidence_storage)
    if storage is None:
        raise ApiError(*_ERRORS["evidence_unavailable"])
    try:
        data = await storage.get(access=access, key=content.key)
        if not data or len(data) > MAX_OBJECT_BYTES:
            raise ValueError
    except EvidenceObjectNotFound:
        raise
    except Exception:
        raise ApiError(*_ERRORS["evidence_unavailable"]) from None
    return StreamingResponse(
        (data[offset : offset + 65536] for offset in range(0, len(data), 65536)),
        media_type=content.media_type,
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox; default-src 'none'",
            "Cross-Origin-Resource-Policy": "same-origin",
            "Content-Disposition": (
                'attachment; filename="evidence.pdf"'
                if content.media_type == "application/pdf"
                else "inline"
            ),
            "Content-Length": str(len(data)),
        },
    )

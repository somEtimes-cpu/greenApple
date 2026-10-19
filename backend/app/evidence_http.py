"""Post-authorization upload transport with fixed, payload-free error envelopes."""

import asyncio
import logging
from collections.abc import Callable, Coroutine
from typing import Annotated, Any, Literal, cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.routing import APIRoute
from pydantic import ValidationError
from sqlalchemy import Engine
from sqlalchemy.orm import Session
from starlette.formparsers import MultiPartException
from starlette.requests import ClientDisconnect

from app import evidence_processing
from app.auth.ledger import InsufficientLedgerRole, LedgerAccess, LedgerNotFound
from app.auth.ledger_http import require_ledger_role
from app.evidence_contracts import (
    EvidenceReorder,
    EvidenceReorderError,
    EvidenceUploadError,
    UploadedEvidenceBundle,
)
from app.evidence_multipart import (
    EvidenceMultipartParser,
    check_multipart_headers,
    prepare_evidence_form,
)
from app.evidence_processing import (
    EvidenceProcessingResult,
    EvidenceProcessingUnavailable,
    request_evidence_processing,
)
from app.evidence_reads import (
    EvidenceBundlePage,
    EvidenceBundleView,
    EvidenceContent,
    get_evidence_bundle_view_for_ledger,
    get_evidence_content_for_ledger,
    list_evidence_bundles_for_ledger,
)
from app.evidence_reorder import reorder_evidence_files_for_ledger
from app.evidence_service import EvidenceNotFound
from app.evidence_state import EvidenceTransitionError
from app.evidence_upload import upload_evidence_bundle
from app.storage import MAX_OBJECT_BYTES, EvidenceObjectNotFound, EvidenceStorage

logger = logging.getLogger(__name__)

_ERRORS = {
    "validation_error": (422, "Invalid evidence upload request."),
    "evidence_file_too_large": (413, "Evidence file exceeds size limit."),
    "evidence_bundle_too_large": (413, "Evidence bundle exceeds size limit."),
    "evidence_file_count_exceeded": (413, "Evidence file count exceeds limit."),
    "request_body_too_large": (413, "Evidence upload request too large."),
    "unsupported_media_type": (415, "Multipart content required."),
    "unsupported_evidence_type": (415, "Unsupported evidence media type."),
    "invalid_evidence_file": (422, "Evidence file cannot be validated."),
    "duplicate_evidence_file": (409, "Duplicate evidence file in bundle."),
    "evidence_upload_unavailable": (503, "Evidence upload unavailable."),
    "evidence_unavailable": (503, "Evidence unavailable."),
    "evidence_processing_unavailable": (503, "Evidence processing unavailable."),
    "evidence_transition_conflict": (409, "Evidence processing changed. Try again."),
    "evidence_bundle_not_reorderable": (409, "Evidence can no longer be reordered."),
    "not_found": (404, "Not found."),
    "insufficient_ledger_role": (403, "Insufficient ledger permission."),
    "internal_error": (500, "Internal error."),
}


class EvidenceHTTPError(HTTPException):
    """Sanitized evidence boundary errors only."""


def _failure(code: str) -> EvidenceHTTPError:
    status, message = _ERRORS[code]
    return EvidenceHTTPError(
        status_code=status,
        detail={"error": {"code": code, "message": message, "details": {}}},
        headers={"Retry-After": "1"} if status == 503 else None,
    )


class _EvidenceRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original = super().get_route_handler()

        async def guarded(request: Request) -> Response:
            try:
                return await original(request)
            except (HTTPException, ClientDisconnect):
                raise
            except (
                EvidenceUploadError,
                EvidenceReorderError,
                EvidenceTransitionError,
                EvidenceProcessingUnavailable,
            ) as error:
                raise _failure(error.code) from None
            except (EvidenceNotFound, EvidenceObjectNotFound, LedgerNotFound):
                raise _failure("not_found") from None
            except InsufficientLedgerRole:
                raise _failure("insufficient_ledger_role") from None
            except Exception:
                raise _failure("internal_error") from None

        return guarded


router = APIRouter(
    prefix="/api/v1/ledgers/{ledger_id}/evidence",
    tags=["evidence"],
    route_class=_EvidenceRoute,
)


async def evidence_error_response(request: Request, exc: Exception) -> JSONResponse:
    error = cast(EvidenceHTTPError, exc)
    return JSONResponse(
        error.detail,
        status_code=error.status_code,
        headers={**(error.headers or {}), "Cache-Control": "no-store"},
    )


@router.post(
    "/bundles",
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
    if request.scope.get("query_string", b""):
        raise EvidenceUploadError("validation_error")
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
            body = await upload_evidence_bundle(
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
        except Exception:
            raise EvidenceUploadError("evidence_upload_unavailable") from None
        uploaded = UploadedEvidenceBundle.model_validate_json(body)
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
    return Response(
        body,
        status_code=201,
        media_type="application/json",
        headers={"Cache-Control": "no-store"},
    )


def _query(request: Request, allowed: set[str]) -> dict[str, str]:
    pairs = list(request.query_params.multi_items())
    values = dict(pairs)
    if len(pairs) != len(values) or values.keys() - allowed:
        raise EvidenceUploadError("validation_error")
    return values


@router.post("/bundles/{bundle_id}/process", response_model=EvidenceProcessingResult)
def process_bundle(
    request: Request,
    response: Response,
    bundle_id: str,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> EvidenceProcessingResult:
    _query(request, set())
    if (
        request.headers.get("content-length", "0") != "0"
        or "transfer-encoding" in request.headers
    ):
        raise EvidenceUploadError("validation_error")
    result = evidence_processing.request_evidence_processing(
        engine=cast(Engine, request.app.state.provisioning_engine),
        access=access,
        bundle_id=_uuid(bundle_id),
    )
    response.status_code = 200 if result.complete else 202
    response.headers["Cache-Control"] = "no-store"
    return result


def _uuid(value: str) -> UUID:
    try:
        if len(value) != 36:
            raise ValueError
        return UUID(value)
    except ValueError:
        raise EvidenceNotFound from None


@router.get("/bundles", response_model=EvidenceBundlePage)
def get_bundles(
    request: Request,
    response: Response,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))],
) -> EvidenceBundlePage:
    values = _query(request, {"limit", "cursor"})
    try:
        raw = values.get("limit", "20")
        if len(raw) > 2 or not raw.isascii() or not raw.isdigit():
            raise ValueError
        limit = int(raw)
        cursor = UUID(values["cursor"]) if "cursor" in values else None
        if not 1 <= limit <= 50 or ("cursor" in values and len(values["cursor"]) != 36):
            raise ValueError
    except ValueError:
        raise EvidenceUploadError("validation_error") from None
    with Session(request.app.state.provisioning_engine) as session:
        result = list_evidence_bundles_for_ledger(
            session=session, access=access, limit=limit, cursor=cursor
        )
    response.headers["Cache-Control"] = "no-store"
    return result


@router.get("/bundles/{bundle_id}", response_model=EvidenceBundleView)
def get_bundle(
    request: Request,
    response: Response,
    bundle_id: str,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))],
) -> EvidenceBundleView:
    values = _query(request, {"after_file_order"})
    raw = values.get("after_file_order", "-1")
    try:
        if raw != "-1" and (len(raw) > 10 or not raw.isascii() or not raw.isdigit()):
            raise ValueError
        after = int(raw)
        if not -1 <= after <= 2147483647:
            raise ValueError
    except ValueError:
        raise EvidenceUploadError("validation_error") from None
    with Session(request.app.state.provisioning_engine) as session:
        result = get_evidence_bundle_view_for_ledger(
            session=session,
            access=access,
            bundle_id=_uuid(bundle_id),
            after_file_order=after,
        )
    response.headers["Cache-Control"] = "no-store"
    return result


@router.put(
    "/bundles/{bundle_id}/order",
    response_model=EvidenceBundleView,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {"schema": EvidenceReorder.model_json_schema()}
            },
        }
    },
)
async def reorder_bundle(
    request: Request,
    response: Response,
    bundle_id: str,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
) -> EvidenceBundleView:
    _query(request, set())
    target = _uuid(bundle_id)
    if (
        request.headers.get("content-type", "").split(";")[0].strip().lower()
        != "application/json"
    ):
        raise _failure("validation_error")
    body = bytearray()
    async for chunk in request.stream():
        if len(chunk) > 65536 - len(body):
            raise _failure("request_body_too_large")
        body.extend(chunk)
    try:
        data = EvidenceReorder.model_validate_json(body)
    except ValidationError:
        raise _failure("validation_error") from None

    def write() -> EvidenceBundleView:
        with Session(request.app.state.provisioning_engine) as session:
            return reorder_evidence_files_for_ledger(
                session=session, access=access, bundle_id=target, data=data
            )

    result = await asyncio.to_thread(write)
    response.headers["Cache-Control"] = "no-store"
    return result


@router.get("/files/{file_id}/download")
async def download_file(
    request: Request,
    file_id: str,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))],
) -> StreamingResponse:
    values = _query(request, {"variant"})
    variant = values.get("variant", "archival")
    if variant not in {"thumbnail", "archival"}:
        raise EvidenceUploadError("validation_error")
    target = _uuid(file_id)

    def read_content() -> EvidenceContent:
        with Session(request.app.state.provisioning_engine) as session:
            return get_evidence_content_for_ledger(
                session=session,
                access=access,
                file_id=target,
                variant=cast(Literal["thumbnail", "archival"], variant),
            )

    content = await asyncio.to_thread(read_content)
    storage = cast(EvidenceStorage | None, request.app.state.evidence_storage)
    if storage is None:
        raise _failure("evidence_unavailable")
    try:
        data = await storage.get(access=access, key=content.key)
        if not data or len(data) > MAX_OBJECT_BYTES:
            raise ValueError
    except EvidenceObjectNotFound:
        raise
    except Exception:
        raise _failure("evidence_unavailable") from None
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

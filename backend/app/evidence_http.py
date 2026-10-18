"""Post-authorization upload transport with fixed, payload-free error envelopes."""

from collections.abc import Callable, Coroutine
from typing import Annotated, Any, cast

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from fastapi.routing import APIRoute
from sqlalchemy import Engine
from starlette.formparsers import MultiPartException
from starlette.requests import ClientDisconnect

from app.auth.ledger import InsufficientLedgerRole, LedgerAccess, LedgerNotFound
from app.auth.ledger_http import require_ledger_role
from app.evidence_contracts import EvidenceUploadError, UploadedEvidenceBundle
from app.evidence_multipart import (
    EvidenceMultipartParser,
    check_multipart_headers,
    prepare_evidence_form,
)
from app.evidence_upload import upload_evidence_bundle
from app.storage import EvidenceStorage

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
            except EvidenceUploadError as error:
                raise _failure(error.code) from None
            except Exception:
                raise _failure("internal_error") from None

        return guarded


router = APIRouter(
    prefix="/api/v1/ledgers/{ledger_id}/evidence/bundles",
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
    "",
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
    finally:
        parser.close_spools()
    return Response(
        body,
        status_code=201,
        media_type="application/json",
        headers={"Cache-Control": "no-store"},
    )

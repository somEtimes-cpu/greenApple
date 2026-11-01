"""Authenticated downloads: no token URLs, content logs or cacheable responses."""

from datetime import date
from typing import Annotated, BinaryIO, Literal, cast

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from starlette.types import Receive, Scope, Send

from app.auth.ledger import LedgerAccess
from app.auth.ledger_http import require_ledger_role
from app.exports.service import (
    ExportTooLarge,
    ExportUnavailable,
    InvalidExportRange,
    export_chunks,
    export_range,
    prepare_export,
)
from app.http.errors import ApiError, ErrorMap, GuardedRoute
from app.http.inputs import query_values, read_empty_body
from app.http.rate_limits import limit_exports
from app.http.session import run_in_session
from app.reports.contracts import ReportStateConflict

_INVALID = (
    422,
    "validation_error",
    "Choose a valid date range of at most five years and CSV or JSON.",
)
_ERRORS: ErrorMap = {
    InvalidExportRange: _INVALID,
    ExportTooLarge: (
        422,
        "export_too_large",
        "Export exceeds the row or size limit. Choose a smaller date range.",
    ),
    ExportUnavailable: (
        503,
        "export_unavailable",
        "Export unavailable. Try again later.",
    ),
    ReportStateConflict: (
        409,
        "report_state_conflict",
        "Stored transaction state requires correction.",
    ),
}
router = APIRouter(
    prefix="/api/v1/ledgers/{ledger_id}/exports",
    tags=["exports"],
    route_class=GuardedRoute,
)


class _ExportResponse(StreamingResponse):
    def __init__(self, spool: BinaryIO, *, format: str, filename: str) -> None:
        self.spool = spool
        super().__init__(
            export_chunks(spool),
            media_type="text/csv" if format == "csv" else "application/json",
            headers={
                "Cache-Control": "no-store",
                "Content-Disposition": f'attachment; filename="{filename}"',
                "X-Content-Type-Options": "nosniff",
            },
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.spool.close()


@router.get("/transactions", dependencies=[Depends(limit_exports)])
async def get_transactions_export(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))],
) -> StreamingResponse:
    values = query_values(
        request,
        {"format", "date_from", "date_to", "include_voided"},
        invalid=_INVALID,
        max_bytes=4096,
    )
    try:
        format = values["format"]
        first, last = (
            date.fromisoformat(values["date_from"]),
            date.fromisoformat(values["date_to"]),
        )
        if (
            format not in {"csv", "json"}
            or first.isoformat() != values["date_from"]
            or last.isoformat() != values["date_to"]
            or values.get("include_voided", "false") not in {"true", "false"}
        ):
            raise ValueError
        export_range(first, last)
    except (KeyError, ValueError, InvalidExportRange):
        raise ApiError(*_INVALID) from None
    await read_empty_body(request, invalid=_INVALID)
    spool = await run_in_session(
        request,
        lambda session: prepare_export(
            session=session,
            access=access,
            format=cast(Literal["csv", "json"], format),
            date_from=first,
            date_to=last,
            include_voided=values.get("include_voided", "false") == "true",
        ),
        _ERRORS,
    )
    return _ExportResponse(
        spool,
        format=format,
        filename=f"transactions-{first}-{last}.{format}",
    )

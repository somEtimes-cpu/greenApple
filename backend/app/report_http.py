"""Authorized monthly report transport with fixed, private failure envelopes."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response

from app.auth.ledger import InsufficientLedgerRole, LedgerAccess
from app.auth.ledger_http import require_ledger_role
from app.http.errors import ApiError, ErrorMap, GuardedRoute
from app.http.inputs import query_values, read_empty_body
from app.http.session import run_in_session
from app.report_contracts import (
    InvalidReportRequest,
    MonthlyReport,
    ReportStateConflict,
    ReportUnavailable,
    parse_month,
)
from app.report_service import get_monthly_report

MAX_REPORT_QUERY_BYTES = 4096


_INVALID = (422, "validation_error", "Invalid monthly report request.")
_ERRORS: ErrorMap = {
    InvalidReportRequest: _INVALID,
    InsufficientLedgerRole: (
        403,
        "insufficient_ledger_role",
        "Insufficient ledger permission.",
    ),
    ReportStateConflict: (
        409,
        "report_state_conflict",
        "Stored transaction state requires correction.",
    ),
    ReportUnavailable: (503, "report_unavailable", "Monthly report unavailable."),
}

router = APIRouter(
    prefix="/api/v1/ledgers/{ledger_id}/reports",
    tags=["reports"],
    route_class=GuardedRoute,
)


def _month_query(request: Request) -> str:
    values = query_values(
        request, {"month"}, invalid=_INVALID, max_bytes=MAX_REPORT_QUERY_BYTES
    )
    if "month" not in values:
        raise ApiError(*_INVALID)
    month = None
    try:
        month = parse_month(values["month"])
    except InvalidReportRequest:
        pass
    if month is None:
        raise ApiError(*_INVALID) from None
    return month


@router.get(
    "/monthly",
    response_model=MonthlyReport,
    openapi_extra={
        "parameters": [
            {
                "name": "month",
                "in": "query",
                "required": True,
                "schema": {"type": "string", "pattern": r"^[0-9]{4}-(0[1-9]|1[0-2])$"},
            }
        ]
    },
)
async def get_monthly_report_response(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))],
) -> Response:
    month = _month_query(request)
    await read_empty_body(request, invalid=_INVALID)
    body = await run_in_session(
        request,
        lambda session: get_monthly_report(access=access, session=session, month=month),
        _ERRORS,
    )
    return Response(
        body, media_type="application/json", headers={"Cache-Control": "no-store"}
    )

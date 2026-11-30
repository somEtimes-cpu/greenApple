"""Authorized monthly report transport with fixed, private failure envelopes."""

from datetime import UTC, date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response

from app.auth.ledger import InsufficientLedgerRole, LedgerAccess
from app.auth.ledger_http import require_ledger_role
from app.http.errors import ApiError, ErrorMap, GuardedRoute
from app.http.inputs import query_values, read_empty_body
from app.http.responses import json_response
from app.http.session import run_in_session
from app.reports.contracts import (
    InvalidReportRequest,
    MonthlyReport,
    ReportStateConflict,
    ReportUnavailable,
    parse_month,
)
from app.reports.range_contracts import (
    CashFlowReport,
    GlanceReport,
    MerchantSpendingReport,
    PersonalSpendingReport,
    report_range,
)
from app.reports.range_service import (
    get_cash_flow_report,
    get_glance_report,
    get_merchant_spending_report,
    get_personal_spending_report,
)
from app.reports.service import get_monthly_report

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
    result = await run_in_session(
        request,
        lambda session: get_monthly_report(access=access, session=session, month=month),
        _ERRORS,
    )
    return json_response(result)


_RANGE_INVALID = (422, "validation_error", "Invalid report date range.")
_RANGE_ERRORS: ErrorMap = {
    **_ERRORS,
    InvalidReportRequest: _RANGE_INVALID,
    ReportUnavailable: (503, "report_unavailable", "Report unavailable."),
}
_RANGE_PARAMETERS = {
    "parameters": [
        {
            "name": name,
            "in": "query",
            "required": True,
            "schema": {"type": "string", "format": "date"},
            "description": "Inclusive business date; at most 24 calendar months.",
        }
        for name in ("date_from", "date_to")
    ]
}


def _range_query(request: Request) -> tuple[date, date]:
    values = query_values(
        request,
        {"date_from", "date_to"},
        invalid=_RANGE_INVALID,
        max_bytes=MAX_REPORT_QUERY_BYTES,
    )
    try:
        return report_range(values.get("date_from"), values.get("date_to"))
    except InvalidReportRequest:
        raise ApiError(*_RANGE_INVALID) from None


@router.get(
    "/cash-flow", response_model=CashFlowReport, openapi_extra=_RANGE_PARAMETERS
)
async def get_cash_flow_response(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))],
) -> Response:
    first, last = _range_query(request)
    await read_empty_body(request, invalid=_RANGE_INVALID)
    result = await run_in_session(
        request,
        lambda session: get_cash_flow_report(
            access=access,
            session=session,
            date_from=first,
            date_to=last,
        ),
        _RANGE_ERRORS,
    )
    return json_response(result)


@router.get(
    "/personal-spending",
    response_model=PersonalSpendingReport,
    openapi_extra=_RANGE_PARAMETERS,
)
async def get_personal_spending_response(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))],
) -> Response:
    first, last = _range_query(request)
    await read_empty_body(request, invalid=_RANGE_INVALID)
    result = await run_in_session(
        request,
        lambda session: get_personal_spending_report(
            access=access,
            session=session,
            date_from=first,
            date_to=last,
        ),
        _RANGE_ERRORS,
    )
    return json_response(result)


@router.get(
    "/merchants", response_model=MerchantSpendingReport, openapi_extra=_RANGE_PARAMETERS
)
async def get_merchant_spending_response(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))],
) -> Response:
    first, last = _range_query(request)
    await read_empty_body(request, invalid=_RANGE_INVALID)
    result = await run_in_session(
        request,
        lambda session: get_merchant_spending_report(
            access=access,
            session=session,
            date_from=first,
            date_to=last,
        ),
        _RANGE_ERRORS,
    )
    return json_response(result)


_GLANCE_INVALID = (422, "validation_error", "Invalid report request.")


@router.get("/glance", response_model=GlanceReport)
async def get_glance_response(
    request: Request,
    access: Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))],
) -> Response:
    """Today, this week and this month in the ledger timezone (weeks start Monday)."""
    query_values(
        request, set(), invalid=_GLANCE_INVALID, max_bytes=MAX_REPORT_QUERY_BYTES
    )
    await read_empty_body(request, invalid=_GLANCE_INVALID)
    now = datetime.now(UTC)
    result = await run_in_session(
        request,
        lambda session: get_glance_report(access=access, session=session, now=now),
        {**_RANGE_ERRORS, InvalidReportRequest: _GLANCE_INVALID},
    )
    return json_response(result)

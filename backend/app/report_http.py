"""Authorized monthly report transport with fixed, private failure envelopes."""

from collections.abc import Callable, Coroutine
from typing import Annotated, Any, cast

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from fastapi.routing import APIRoute
from sqlalchemy import Engine
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from app.auth.ledger import InsufficientLedgerRole, LedgerAccess
from app.auth.ledger_http import require_ledger_role
from app.report_contracts import (
    InvalidReportRequest,
    MonthlyReport,
    ReportStateConflict,
    ReportUnavailable,
    parse_month,
)
from app.report_service import get_monthly_report

MAX_REPORT_QUERY_BYTES = 4096


class ReportHTTPError(HTTPException):
    """Payload-free errors for the monthly report resource."""


def _failure(status: int, code: str, message: str) -> ReportHTTPError:
    return ReportHTTPError(
        status_code=status,
        detail={"error": {"code": code, "message": message, "details": {}}},
        headers={"Retry-After": "1"} if status == 503 else None,
    )


def _invalid() -> ReportHTTPError:
    return _failure(422, "validation_error", "Invalid monthly report request.")


class _ReportRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original = super().get_route_handler()

        async def guarded(request: Request) -> Response:
            try:
                return await original(request)
            except (HTTPException, ClientDisconnect):
                raise
            except Exception:
                pass
            raise _failure(500, "internal_error", "Internal error.") from None

        return guarded


router = APIRouter(
    prefix="/api/v1/ledgers/{ledger_id}/reports",
    tags=["reports"],
    route_class=_ReportRoute,
)


def _month_query(request: Request) -> str:
    if len(request.scope.get("query_string", b"")) > MAX_REPORT_QUERY_BYTES:
        raise _invalid()
    entries = request.query_params.multi_items()
    if len(entries) != 1 or entries[0][0] != "month":
        raise _invalid()
    month = None
    try:
        month = parse_month(entries[0][1])
    except InvalidReportRequest:
        pass
    if month is None:
        raise _invalid() from None
    return month


def _service_failure(error: Exception) -> ReportHTTPError:
    if isinstance(error, InvalidReportRequest):
        return _invalid()
    if isinstance(error, InsufficientLedgerRole):
        return _failure(
            403, "insufficient_ledger_role", "Insufficient ledger permission."
        )
    if isinstance(error, ReportStateConflict):
        return _failure(
            409,
            "report_state_conflict",
            "Stored transaction state requires correction.",
        )
    if isinstance(error, ReportUnavailable):
        return _failure(503, "report_unavailable", "Monthly report unavailable.")
    return _failure(500, "internal_error", "Internal error.")


async def _run(request: Request, *, access: LedgerAccess, month: str) -> bytes:
    def worker() -> bytes:
        with Session(cast(Engine, request.app.state.provisioning_engine)) as session:
            return get_monthly_report(access=access, session=session, month=month)

    try:
        return await run_in_threadpool(worker)
    except Exception as error:
        failure = _service_failure(error)
    # Worker and session unwind before publishing even a sanitized error.
    raise failure from None


async def report_error_response(request: Request, exc: Exception) -> JSONResponse:
    error = cast(ReportHTTPError, exc)
    return JSONResponse(
        error.detail,
        status_code=error.status_code,
        headers={**(error.headers or {}), "Cache-Control": "no-store"},
    )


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
    async for chunk in request.stream():
        if chunk:
            raise _invalid()
    body = await _run(request, access=access, month=month)
    return Response(
        body, media_type="application/json", headers={"Cache-Control": "no-store"}
    )

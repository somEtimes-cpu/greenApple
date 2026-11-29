"""Fixed public errors keep private exception payloads out of HTTP responses."""

import logging
import traceback
from collections.abc import Callable, Coroutine, Mapping
from pathlib import Path
from typing import Any, cast

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, Response
from fastapi.routing import APIRoute
from starlette.requests import ClientDisconnect

type ErrorSpec = tuple[int, str, str]
type ErrorMap = Mapping[type[Exception], ErrorSpec | Callable[[Any], ErrorSpec] | None]
INTERNAL_ERROR: ErrorSpec = (500, "internal_error", "Internal error.")
NOT_FOUND: ErrorSpec = (404, "not_found", "Not found.")

logger = logging.getLogger(__name__)


_PACKAGE_ROOT = Path(__file__).resolve().parents[1]


def _frame_text(frame: traceback.FrameSummary) -> str:
    path = Path(frame.filename)
    if path.is_relative_to(_PACKAGE_ROOT):
        name = f"app/{path.relative_to(_PACKAGE_ROOT)}"
    else:
        name = path.name
    return f"{name}:{frame.lineno}:{frame.name}"


def failure_site(error: BaseException) -> str:
    """Where it failed, never what it held: the last app frame, then the innermost."""
    frames = traceback.extract_tb(error.__traceback__)
    if not frames:
        return "unknown"
    ours = [f for f in frames if Path(f.filename).is_relative_to(_PACKAGE_ROOT)]
    sites = [_frame_text(ours[-1])] if ours else []
    if not ours or ours[-1] is not frames[-1]:
        sites.append(_frame_text(frames[-1]))
    return " > ".join(sites)


class ApiError(HTTPException):
    """Expose only an explicitly chosen public error envelope."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(
            status_code=status,
            detail={"error": {"code": code, "message": message, "details": {}}},
            headers={"Retry-After": "1"} if status == 503 else None,
        )


def mapped_error(error: Exception, error_map: ErrorMap) -> ApiError:
    """Keep domain exception details private after resource cleanup completes."""
    for kind, spec in error_map.items():
        if isinstance(error, kind):
            if spec is None:
                raise error
            return ApiError(*(spec(error) if callable(spec) else spec))
    return ApiError(*INTERNAL_ERROR)


async def api_error_response(request: Request, exc: Exception) -> JSONResponse:
    """Prevent shared caches from retaining private resource failures."""
    error = cast(ApiError, exc)
    return JSONResponse(
        error.detail,
        status_code=error.status_code,
        headers={**(error.headers or {}), "Cache-Control": "no-store"},
    )


class GuardedRoute(APIRoute):
    """Sanitize unexpected parsing and publication failures without retrying commits."""

    error_map: ErrorMap = {}

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original = super().get_route_handler()

        async def guarded(request: Request) -> Response:
            try:
                return await original(request)
            except (HTTPException, ClientDisconnect):
                raise
            except Exception as error:
                failure = mapped_error(error, self.error_map)
                if failure.status_code >= 500:
                    # Type and code location only: messages can carry private values.
                    logger.warning(
                        '{"event":"request_failed","route":"%s","status":%d,'
                        '"error":"%s","at":"%s"}',
                        self.path,
                        failure.status_code,
                        type(error).__qualname__,
                        failure_site(error),
                    )
            raise failure from None

        return guarded

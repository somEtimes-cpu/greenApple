"""Fixed public errors keep private exception payloads out of HTTP responses."""

from collections.abc import Callable, Coroutine, Mapping
from typing import Any, cast

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, Response
from fastapi.routing import APIRoute
from starlette.requests import ClientDisconnect

type ErrorSpec = tuple[int, str, str]
type ErrorMap = Mapping[type[Exception], ErrorSpec | Callable[[Any], ErrorSpec] | None]
INTERNAL_ERROR: ErrorSpec = (500, "internal_error", "Internal error.")
NOT_FOUND: ErrorSpec = (404, "not_found", "Not found.")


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
            raise failure from None

        return guarded

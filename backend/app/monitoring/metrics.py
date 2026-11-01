"""Single-process error totals, served only inside the unpublished API network."""

from uuid import uuid4

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class ErrorMetrics:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.process = str(uuid4())
        self.count = 0

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if scope["path"] == "/internal/metrics/errors":
            response = (
                JSONResponse(
                    {"process": self.process, "count": self.count},
                    headers={"Cache-Control": "no-store"},
                )
                if scope["method"] == "GET"
                else JSONResponse({}, status_code=405)
            )
            await response(scope, receive, send)
            return

        started = False

        async def counted_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                if 500 <= message["status"] <= 599:
                    self.count += 1
            await send(message)

        try:
            await self.app(scope, receive, counted_send)
        except Exception:
            # Starlette's outer ServerErrorMiddleware emits 500 after this returns.
            if not started:
                self.count += 1
            raise

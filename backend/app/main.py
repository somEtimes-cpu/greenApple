"""Application entrypoint and dependency-free liveness probe."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from http.cookiejar import CookieJar, DefaultCookiePolicy
from typing import Literal

import httpx
from fastapi import FastAPI
from pydantic import BaseModel

from app.auth.http import AuthHTTPError, auth_error_response
from app.auth.jwks import JwksCache
from app.auth.settings import AuthSettings
from app.auth.supabase import SupabaseIdentityVerifier


class LivenessResponse(BaseModel):
    status: Literal["ok"] = "ok"


def live() -> LivenessResponse:
    return LivenessResponse()


def create_app(
    *,
    auth_settings: AuthSettings | None = None,
    auth_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        try:
            settings = auth_settings or AuthSettings.from_environment()
        except ValueError:
            raise ValueError("Invalid authentication configuration") from None
        # No HTTP wire/debug output: URLs and exception context can expose inputs.
        for name in ("httpx", "httpcore", "uvicorn.access"):
            logging.getLogger(name).setLevel(logging.WARNING)
        async with httpx.AsyncClient(
            transport=auth_transport,
            trust_env=False,
            follow_redirects=False,
            # JWKS retrieval is stateless even when a provider sets cookies.
            cookies=CookieJar(policy=DefaultCookiePolicy(allowed_domains=[])),
        ) as client:
            cache = JwksCache(settings, client)
            application.state.auth_client = client
            application.state.identity_verifier = SupabaseIdentityVerifier(
                settings, cache
            )
            try:
                yield
            finally:
                await cache.aclose()

    application = FastAPI(title="Personal Expense Intelligence", lifespan=lifespan)
    application.add_exception_handler(AuthHTTPError, auth_error_response)
    application.add_api_route("/health/live", live, response_model=LivenessResponse)
    return application


app = create_app()

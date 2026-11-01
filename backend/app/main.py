"""Application entrypoint, liveness and bounded dependency readiness."""

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from http.cookiejar import CookieJar, DefaultCookiePolicy
from typing import Literal

import httpx
from fastapi import FastAPI
from pydantic import BaseModel

from app.accounts.http import router as account_router
from app.auth.http import AuthHTTPError
from app.auth.jwks import JwksCache
from app.auth.settings import AuthSettings
from app.auth.signup import SignupSettings
from app.auth.supabase import SupabaseIdentityVerifier
from app.categories.http import (
    router as category_router,
)
from app.category_preferences.http import router as category_preference_router
from app.decision_shadow.client import DecisionSettings
from app.evidence.contracts import EvidenceUploadLimits
from app.evidence.http import router as evidence_router
from app.exports.http import router as export_router
from app.extraction.ocr import create_ocr_provider
from app.health import ready
from app.http import rate_limits
from app.http.errors import ApiError, api_error_response
from app.merchants.http import router as merchant_router
from app.monitoring.metrics import ErrorMetrics
from app.monthly_targets.http import router as monthly_target_router
from app.payment_methods.http import router as payment_method_router
from app.proposals.http import router as proposal_router
from app.proposals.semantic import create_semantic_provider
from app.provisioning.http import (
    me_auth_error_response,
    router,
)
from app.provisioning.settings import ProvisioningSettings, make_engine
from app.reimbursements.http import router as reimbursement_router
from app.reports.http import router as report_router
from app.storage import EvidenceStorage
from app.storage.s3 import S3EvidenceStorage
from app.storage.settings import EvidenceStorageSettings
from app.transactions.http import router as transaction_router


class LivenessResponse(BaseModel):
    status: Literal["ok"] = "ok"


def live() -> LivenessResponse:
    return LivenessResponse()


def create_app(
    *,
    auth_settings: AuthSettings | None = None,
    auth_transport: httpx.AsyncBaseTransport | None = None,
    provisioning_settings: ProvisioningSettings | None = None,
    storage_settings: EvidenceStorageSettings | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        application.state.signup_settings = SignupSettings.from_environment()
        application.state.trusted_proxy = rate_limits.trusted_proxy_enabled()
        application.state.rate_limit_store = None
        application.state.ocr_provider = create_ocr_provider()
        application.state.semantic_provider = create_semantic_provider()
        DecisionSettings.from_environment()
        try:
            settings = auth_settings or AuthSettings.from_environment()
        except ValueError:
            raise ValueError("Invalid authentication configuration") from None
        try:
            provisioning = (
                provisioning_settings or ProvisioningSettings.from_environment()
            )
            upload_limits = EvidenceUploadLimits.from_environment()
            engine = make_engine(provisioning)
        except ValueError:
            raise ValueError("Invalid provisioning configuration") from None
        application.state.provisioning_settings = provisioning
        application.state.evidence_upload_limits = upload_limits
        application.state.provisioning_engine = engine
        application.state.trusted_issuer = settings.issuer
        application.state.require_aal2_for_enrolled = settings.require_aal2_for_enrolled
        # No HTTP wire/debug output: URLs and exception context can expose inputs.
        for name in ("httpx", "httpcore", "uvicorn.access"):
            logging.getLogger(name).setLevel(logging.WARNING)
        try:
            application.state.rate_limit_store = rate_limits.create_store()
            storage: EvidenceStorage | None = None
            if storage_settings is not None or os.environ.get("S3_ENDPOINT_URL"):
                storage = await S3EvidenceStorage.open(
                    storage_settings or EvidenceStorageSettings.from_environment()
                )
            application.state.evidence_storage = storage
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
        finally:
            try:
                if application.state.evidence_storage is not None:
                    await application.state.evidence_storage.aclose()
            finally:
                application.state.evidence_storage = None
                engine.dispose()
                if application.state.rate_limit_store is not None:
                    await application.state.rate_limit_store.aclose()

    application = FastAPI(title="Personal Expense Intelligence", lifespan=lifespan)
    application.add_middleware(ErrorMetrics)
    application.state.evidence_storage = None
    application.add_exception_handler(AuthHTTPError, me_auth_error_response)
    application.add_exception_handler(ApiError, api_error_response)
    application.include_router(router)
    application.include_router(account_router)
    application.include_router(category_router)
    application.include_router(category_preference_router)
    application.include_router(merchant_router)
    application.include_router(payment_method_router)
    application.include_router(transaction_router)
    application.include_router(merchant_router)
    application.include_router(reimbursement_router)
    application.include_router(evidence_router)
    application.include_router(export_router)
    application.include_router(proposal_router)
    application.include_router(report_router)
    application.include_router(monthly_target_router)
    application.add_api_route("/health/live", live, response_model=LivenessResponse)
    application.add_api_route("/healthz", ready, methods=["GET"])
    return application


app = create_app()

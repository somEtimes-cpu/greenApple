"""Application entrypoint and dependency-free liveness probe."""

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from http.cookiejar import CookieJar, DefaultCookiePolicy
from typing import Literal

import httpx
from fastapi import FastAPI
from pydantic import BaseModel

from app.auth.http import AuthHTTPError
from app.auth.jwks import JwksCache
from app.auth.ledger_http import (
    LedgerAuthorizationHTTPError,
    ledger_authorization_error_response,
)
from app.auth.settings import AuthSettings
from app.auth.supabase import SupabaseIdentityVerifier
from app.category_http import (
    CategoryHTTPError,
    category_error_response,
)
from app.category_http import (
    router as category_router,
)
from app.evidence_contracts import EvidenceUploadLimits
from app.evidence_http import EvidenceHTTPError, evidence_error_response
from app.evidence_http import router as evidence_router
from app.monthly_target_http import (
    MonthlyTargetHTTPError,
    monthly_target_error_response,
)
from app.monthly_target_http import router as monthly_target_router
from app.ocr import create_ocr_provider
from app.payment_method_http import (
    PaymentMethodHTTPError,
    payment_method_error_response,
)
from app.payment_method_http import router as payment_method_router
from app.proposal_http import router as proposal_router
from app.provisioning.http import (
    ProvisioningHTTPError,
    me_auth_error_response,
    provisioning_error_response,
    router,
)
from app.provisioning.settings import ProvisioningSettings, make_engine
from app.report_http import ReportHTTPError, report_error_response
from app.report_http import router as report_router
from app.storage import EvidenceStorage
from app.storage.s3 import S3EvidenceStorage
from app.storage.settings import EvidenceStorageSettings
from app.transaction_http import TransactionHTTPError, transaction_error_response
from app.transaction_http import router as transaction_router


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
        application.state.ocr_provider = create_ocr_provider()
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
        # No HTTP wire/debug output: URLs and exception context can expose inputs.
        for name in ("httpx", "httpcore", "uvicorn.access"):
            logging.getLogger(name).setLevel(logging.WARNING)
        try:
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

    application = FastAPI(title="Personal Expense Intelligence", lifespan=lifespan)
    application.state.evidence_storage = None
    application.add_exception_handler(AuthHTTPError, me_auth_error_response)
    application.add_exception_handler(
        LedgerAuthorizationHTTPError, ledger_authorization_error_response
    )
    application.add_exception_handler(
        ProvisioningHTTPError, provisioning_error_response
    )
    application.include_router(router)
    application.add_exception_handler(CategoryHTTPError, category_error_response)
    application.include_router(category_router)
    application.add_exception_handler(
        PaymentMethodHTTPError, payment_method_error_response
    )
    application.include_router(payment_method_router)
    application.add_exception_handler(TransactionHTTPError, transaction_error_response)
    application.include_router(transaction_router)
    application.add_exception_handler(EvidenceHTTPError, evidence_error_response)
    application.include_router(evidence_router)
    application.include_router(proposal_router)
    application.add_exception_handler(ReportHTTPError, report_error_response)
    application.include_router(report_router)
    application.add_exception_handler(
        MonthlyTargetHTTPError, monthly_target_error_response
    )
    application.include_router(monthly_target_router)
    application.add_api_route("/health/live", live, response_model=LivenessResponse)
    return application


app = create_app()

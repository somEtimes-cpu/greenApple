import copy
import json
import os
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import datetime, tzinfo
from pathlib import Path
from typing import Self
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import httpx
import jwt
import pytest
from alembic.config import Config
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Connection, Engine, create_engine, delete, select, text
from sqlalchemy.engine import make_url
from tenant_support import TenantScenario

from alembic import command
from app.auth.settings import AuthSettings
from app.http import rate_limits
from app.main import create_app
from app.models import Category, Ledger, LedgerMembership, User
from app.provisioning.settings import ProvisioningSettings, make_engine


@pytest.fixture(autouse=True)
def isolated_rate_limit_store(monkeypatch: pytest.MonkeyPatch) -> None:
    # Existing resource tests keep real auth/authorization without sharing quotas.
    store = AsyncMock()
    store.eval.return_value = 0
    monkeypatch.setattr(rate_limits, "create_store", lambda: store)
    monkeypatch.delenv("TRUSTED_PROXY", raising=False)


@pytest.fixture(autouse=True)
def synthetic_provisioning_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    # Legacy resource tests explicitly exercise public admission, never operator config.
    monkeypatch.setenv("SIGNUP_POLICY", "public")
    monkeypatch.delenv("SIGNUP_ALLOWLIST", raising=False)
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql+psycopg://localhost/greenapple_unreachable_test"
    )
    monkeypatch.setenv("DEFAULT_LEDGER_TIMEZONE", "America/Chicago")


def _checked_test_database_url(raw_url: str) -> str:
    url = make_url(raw_url)
    if (
        url.get_backend_name() != "postgresql"
        or url.host not in {"127.0.0.1", "localhost"}
        or url.database is None
        or not (
            url.database.startswith("greenapple_") and url.database.endswith("_test")
        )
        or url.query
    ):
        raise ValueError("Tests require a local PostgreSQL greenapple_*_test database")
    return raw_url


def _require_empty_schema(connection: Connection) -> None:
    occupied = connection.execute(
        text(
            "SELECT count(*) FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE left(n.nspname, 3) <> 'pg_' "
            "AND n.nspname <> 'information_schema' "
            "AND c.relkind IN ('r', 'p', 'v', 'm', 'S')"
        )
    ).scalar_one()
    if occupied:
        raise ValueError("The PostgreSQL test database is not empty")


def migration_config(engine: Engine) -> Config:
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    config.set_main_option(
        "sqlalchemy.url",
        engine.url.render_as_string(hide_password=False).replace("%", "%%"),
    )
    return config


@pytest.fixture(scope="session")
def postgres_engine() -> Iterator[Engine]:
    raw_url = os.environ.get("GREENAPPLE_TEST_DATABASE_URL")
    if raw_url is None:
        pytest.skip(
            "GREENAPPLE_TEST_DATABASE_URL is required for PostgreSQL integration tests"
        )
    engine = create_engine(_checked_test_database_url(raw_url))
    try:
        with engine.connect() as connection:
            _require_empty_schema(connection)
        config = migration_config(engine)
        command.upgrade(config, "head")
        try:
            yield engine
        finally:
            command.downgrade(config, "base")
            # Downgrading keeps Alembic's own table; drop it so the next run sees
            # the empty schema it requires.
            with engine.begin() as connection:
                connection.execute(text("DROP TABLE IF EXISTS alembic_version"))
    finally:
        engine.dispose()


@pytest.fixture
def provisioning_settings(postgres_engine: Engine) -> ProvisioningSettings:
    return ProvisioningSettings(
        database_url=SecretStr(
            postgres_engine.url.render_as_string(hide_password=False)
        ),
        default_ledger_timezone="America/Chicago",
    )


@pytest.fixture
def provisioning_engine(
    provisioning_settings: ProvisioningSettings,
) -> Iterator[Engine]:
    engine = make_engine(provisioning_settings)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def owned_rows(postgres_engine: Engine) -> Iterator[tuple[list[str], list[UUID]]]:
    subjects: list[str] = [str(uuid4())]
    ledger_ids: list[UUID] = []
    try:
        yield subjects, ledger_ids
    finally:
        with postgres_engine.begin() as connection:
            user_ids = list(
                connection.scalars(
                    select(User.id).where(User.auth_subject.in_(subjects))
                )
            )
            ledger_ids.extend(
                connection.scalars(
                    select(LedgerMembership.ledger_id).where(
                        LedgerMembership.user_id.in_(user_ids)
                    )
                )
            )
            connection.execute(
                delete(Category).where(Category.ledger_id.in_(ledger_ids))
            )
            connection.execute(
                delete(LedgerMembership).where(
                    LedgerMembership.ledger_id.in_(ledger_ids)
                )
            )
            connection.execute(delete(Ledger).where(Ledger.id.in_(ledger_ids)))
            connection.execute(delete(User).where(User.id.in_(user_ids)))


@pytest.fixture
def auth_settings() -> AuthSettings:
    return AuthSettings(
        provider="supabase",
        issuer="https://auth.example.invalid/auth/v1",
        audience="authenticated",
        jwks_url="https://auth.example.invalid/auth/v1/.well-known/jwks.json",
    )


@dataclass
class SigningKey:
    kid: str
    algorithm: str
    private: rsa.RSAPrivateKey | ec.EllipticCurvePrivateKey

    def jwk(self) -> dict[str, object]:
        if isinstance(self.private, rsa.RSAPrivateKey):
            encoded = jwt.algorithms.RSAAlgorithm.to_jwk(self.private.public_key())
        else:
            encoded = jwt.algorithms.ECAlgorithm.to_jwk(self.private.public_key())
        result: dict[str, object] = json.loads(encoded)
        return {**result, "kid": self.kid, "alg": self.algorithm, "use": "sig"}

    def token(self, claims: dict[str, object], **headers: object) -> str:
        return jwt.api_jws.encode(
            json.dumps(claims).encode(),
            self.private,
            algorithm=self.algorithm,
            headers={"kid": self.kid, **headers},
        )


@pytest.fixture(scope="session")
def signing_keys() -> list[SigningKey]:
    return [
        SigningKey("rsa-a", "RS256", rsa.generate_private_key(65537, 2048)),
        SigningKey("ec-b", "ES256", ec.generate_private_key(ec.SECP256R1())),
    ]


@pytest.fixture
def wall_clock(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    clock = [1893456000.0]  # 2030-01-01 UTC

    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> Self:
            return cls.fromtimestamp(clock[0], tz=tz)

    monkeypatch.setattr(jwt.api_jwt, "datetime", FrozenDatetime)
    return clock


@pytest.fixture
def claims(wall_clock: list[float], auth_settings: AuthSettings) -> dict[str, object]:
    return {
        "iss": auth_settings.issuer,
        "aud": "authenticated",
        "sub": "subject-sentinel",
        "iat": int(wall_clock[0]),
        "exp": int(wall_clock[0]) + 3600,
        "role": "authenticated",
        "is_anonymous": False,
    }


@pytest.fixture
def tenant_scenario(
    provisioning_engine: Engine,
) -> Callable[[], AbstractContextManager[TenantScenario]]:
    @contextmanager
    def scenario() -> Iterator[TenantScenario]:
        owned = TenantScenario(provisioning_engine)
        try:
            yield owned
        finally:
            try:
                owned.cleanup()
            finally:
                owned._close()

    return scenario


@pytest.fixture
def token_for(
    claims: dict[str, object],
    signing_keys: list[SigningKey],
) -> Callable[..., str]:
    def token(
        *, subject: str, email: str | None = None, display_name: str | None = None
    ) -> str:
        payload = copy.deepcopy(claims)
        payload["sub"] = subject
        payload.pop("email", None)
        payload.pop("user_metadata", None)
        if email is not None:
            payload["email"] = email
        if display_name is not None:
            payload["user_metadata"] = {"full_name": display_name}
        return signing_keys[0].token(payload)

    return token


@pytest.fixture
def tenant_client(
    auth_settings: AuthSettings,
    provisioning_settings: ProvisioningSettings,
    signing_keys: list[SigningKey],
) -> Callable[..., AbstractContextManager[TestClient]]:
    @contextmanager
    def client(
        *, attach_routes: Callable[[FastAPI], None] | None = None
    ) -> Iterator[TestClient]:
        app = create_app(
            auth_settings=auth_settings,
            provisioning_settings=provisioning_settings,
            auth_transport=httpx.MockTransport(
                lambda _: httpx.Response(200, json={"keys": [signing_keys[0].jwk()]})
            ),
        )
        if attach_routes is not None:
            attach_routes(app)
        with TestClient(app) as running:
            yield running

    return client

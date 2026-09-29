import json
from dataclasses import dataclass
from datetime import datetime, tzinfo
from typing import Self

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec, rsa

from app.auth.settings import AuthSettings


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

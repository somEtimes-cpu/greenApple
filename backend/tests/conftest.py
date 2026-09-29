import json
from dataclasses import dataclass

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
        return jwt.encode(
            claims,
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

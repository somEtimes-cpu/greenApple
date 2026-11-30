"""Native signed Supabase assurance claims; no provider network calls."""

from datetime import UTC, datetime

import httpx
import pytest
from conftest import SigningKey
from fastapi.testclient import TestClient
from test_auth_http import protected_app

from app.auth.settings import AuthSettings


@pytest.mark.parametrize(
    "aal,methods",
    [
        ("aal1", ["password"]),
        ("aal1", ["password", "totp"]),
        ("aal2", ["password", "totp"]),
        ("aal1", ["totp"]),
        ("aal1", []),
    ],
)
def test_signed_assurance_does_not_infer_enrollment_from_history(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    claims: dict[str, object],
    aal: str,
    methods: list[str],
) -> None:
    app = protected_app(
        auth_settings,
        httpx.MockTransport(
            lambda _: httpx.Response(200, json={"keys": [signing_keys[0].jwk()]})
        ),
    )
    claims.update(
        aal=aal,
        amr=[{"method": method, "timestamp": claims["iat"]} for method in methods],
    )
    with TestClient(app) as client:
        response = client.get(
            "/test-identity",
            headers={"Authorization": "Bearer " + signing_keys[0].token(claims)},
        )
    assert response.status_code == 200
    assert response.json()["assurance_level"] == aal
    authenticated_at = response.json()["authenticated_at"]
    if methods:
        assert datetime.fromisoformat(authenticated_at) == datetime(
            2030, 1, 1, tzinfo=UTC
        )
    else:
        assert authenticated_at is None


@pytest.mark.parametrize(
    "field,value",
    [
        ("aal", None),
        ("aal", "aal3"),
        ("aal", 2),
        ("aal", ["aal2"]),
        ("amr", None),
        ("amr", "totp"),
        ("amr", {"method": "totp", "timestamp": 1893456000}),
        ("amr", ["totp"]),
        ("amr", [{}]),
        ("amr", [{"method": "", "timestamp": 1893456000}]),
        ("amr", [{"method": "x" * 65, "timestamp": 1893456000}]),
        ("amr", [{"method": "totp", "timestamp": True}]),
        ("amr", [{"method": "totp", "timestamp": "1893456000"}]),
        ("amr", [{"method": "totp", "timestamp": -1}]),
        ("amr", [{"method": "totp", "timestamp": 1893456001}]),
        ("amr", [{"method": "password", "timestamp": 1893456000}] * 33),
    ],
)
def test_malformed_native_mfa_claims_fail_closed(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    claims: dict[str, object],
    field: str,
    value: object,
) -> None:
    app = protected_app(
        auth_settings,
        httpx.MockTransport(
            lambda _: httpx.Response(200, json={"keys": [signing_keys[0].jwk()]})
        ),
    )
    claims.update(aal="aal2", amr=[])
    claims[field] = value
    with TestClient(app) as client:
        response = client.get(
            "/test-identity",
            headers={"Authorization": "Bearer " + signing_keys[0].token(claims)},
        )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_token"


def test_user_metadata_cannot_grant_assurance(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    claims: dict[str, object],
) -> None:
    app = protected_app(
        auth_settings,
        httpx.MockTransport(
            lambda _: httpx.Response(200, json={"keys": [signing_keys[0].jwk()]})
        ),
    )
    claims.update(
        aal="aal1",
        amr=[{"method": "totp", "timestamp": claims["iat"]}],
        user_metadata={"aal": "aal2", "mfa_verified": True},
    )
    with TestClient(app) as client:
        response = client.get(
            "/test-identity",
            headers={"Authorization": "Bearer " + signing_keys[0].token(claims)},
        )
    assert auth_settings.require_aal2_for_enrolled is True
    assert response.status_code == 200
    assert response.json()["assurance_level"] == "aal1"


@pytest.mark.parametrize("value,expected", [("true", True), ("false", False)])
def test_mfa_policy_environment_setting(
    auth_settings: AuthSettings,
    monkeypatch: pytest.MonkeyPatch,
    value: str,
    expected: bool,
) -> None:
    for name in ("provider", "issuer", "audience", "jwks_url"):
        monkeypatch.setenv(f"AUTH_{name.upper()}", getattr(auth_settings, name))
    monkeypatch.setenv("AUTH_REQUIRE_AAL2_FOR_ENROLLED", value)
    assert AuthSettings.from_environment().require_aal2_for_enrolled is expected

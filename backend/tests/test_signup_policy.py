import hashlib
import json
import logging
from collections.abc import Callable
from contextlib import AbstractContextManager
from uuid import UUID

import httpx
import pytest
from conftest import SigningKey
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from test_provisioning_postgres import counts, graph_snapshot

from app.auth.settings import AuthSettings
from app.auth.signup import SignupSettings
from app.main import create_app


def test_default_is_invite_only_and_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SIGNUP_POLICY")
    settings = SignupSettings.from_environment()
    assert settings == SignupSettings()


def test_allowlist_normalization_and_private_representation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "SIGNUP_ALLOWLIST", " Alice@Example.COM,sub:Exact-ID,alice@example.com "
    )
    settings = SignupSettings.from_environment()
    assert settings.emails == frozenset({"alice@example.com"})
    assert settings.subjects == frozenset({"Exact-ID"})
    assert "alice" not in repr(settings) and "Exact-ID" not in repr(settings)


@pytest.mark.parametrize("policy", ["invite_only", "public"])
@pytest.mark.parametrize(
    "entry",
    [
        "not-an-email",
        "a@",
        "@example.com",
        "a@@example.com",
        "a@-example.com",
        "a..b@example.com",
        "a@example..com",
        "*@example.com",
        " ",
        "a@example.com,",
        ",sub:valid",
        "sub:",
        "sub:has space",
        "sub:a\nb",
        "sub:" + "a" * 256,
        "a" * 65 + "@example.com",
        "Name <a@example.com>",
    ],
)
def test_invalid_entries_fail_startup_without_disclosing_input(
    monkeypatch: pytest.MonkeyPatch,
    auth_settings: AuthSettings,
    policy: str,
    entry: str,
) -> None:
    monkeypatch.setenv("SIGNUP_POLICY", policy)
    monkeypatch.setenv("SIGNUP_ALLOWLIST", entry)
    app = create_app(auth_settings=auth_settings)
    with pytest.raises(ValueError, match="^Invalid signup configuration$"):
        with TestClient(app):
            pytest.fail("invalid signup configuration started")


@pytest.mark.parametrize("policy", ["", "allowlist", "PUBLIC", "invite-only"])
def test_invalid_policy_fails_startup(
    monkeypatch: pytest.MonkeyPatch, auth_settings: AuthSettings, policy: str
) -> None:
    monkeypatch.setenv("SIGNUP_POLICY", policy)
    with pytest.raises(ValueError, match="^Invalid signup configuration$"):
        with TestClient(create_app(auth_settings=auth_settings)):
            pytest.fail("invalid policy started")


@pytest.mark.parametrize(
    "policy,entry,email,verification,allowed",
    [
        ("invite_only", "invited@example.com", "Invited@EXAMPLE.com", True, True),
        ("invite_only", "INVITED@EXAMPLE.COM", "invited@example.com", True, True),
        ("invite_only", "k@example.com", "\u212a@example.com", True, False),
        ("invite_only", "sub:{subject}", "\u212a@example.com", True, True),
        ("public", "", "\u212a@example.com", True, True),
        ("invite_only", "invited@example.com", "invited@example.com", False, False),
        ("invite_only", "invited@example.com", "invited@example.com", None, False),
        ("invite_only", "invited@example.com", "invited@example.com", "true", False),
        ("invite_only", "invited@example.com", "invited@example.com", 1, False),
        ("invite_only", "invited@example.com", "invited@example.com", "missing", False),
        ("invite_only", "sub:{subject}", None, False, True),
        ("invite_only", "sub:unrelated", "other@example.com", True, False),
        ("invite_only", "", "other@example.com", True, False),
        ("public", "", "other@example.com", False, True),
        ("public", "", None, "missing", True),
    ],
)
def test_signed_identity_admission_and_atomic_provisioning(
    monkeypatch: pytest.MonkeyPatch,
    tenant_client: Callable[..., AbstractContextManager[TestClient]],
    provisioning_engine: Engine,
    owned_rows: tuple[list[str], list[UUID]],
    signing_keys: list[SigningKey],
    claims: dict[str, object],
    caplog: pytest.LogCaptureFixture,
    policy: str,
    entry: str,
    email: str | None,
    verification: object,
    allowed: bool,
) -> None:
    subject = owned_rows[0][0]
    monkeypatch.setenv("SIGNUP_POLICY", policy)
    monkeypatch.setenv("SIGNUP_ALLOWLIST", entry.format(subject=subject))
    claims.update(sub=subject, email=email, user_metadata={"email_verified": True})
    if verification != "missing":
        claims["email_verified"] = verification
    token = signing_keys[0].token(claims)
    assert counts(provisioning_engine) == (0, 0, 0, 0)
    with caplog.at_level(logging.INFO), tenant_client() as client:
        response = client.get(
            "/api/v1/me", headers={"Authorization": f"Bearer {token}"}
        )
    assert response.status_code == (200 if allowed else 403)
    if allowed:
        assert counts(provisioning_engine)[:3] == (1, 1, 1)
        assert counts(provisioning_engine)[3] > 0
    else:
        assert response.json() == {
            "error": {
                "code": "not_invited",
                "message": "This app is invite-only.",
                "details": {},
            }
        }
        assert response.headers["cache-control"] == "no-store"
        assert "retry-after" not in response.headers
        assert counts(provisioning_engine) == (0, 0, 0, 0)
        events = [
            json.loads(record.message)
            for record in caplog.records
            if record.name == "app.auth.http"
        ]
        assert events == [
            {
                "event": "signup_access_denied",
                "subject_hash": hashlib.sha256(
                    f"{claims['iss']}\0{subject}".encode()
                ).hexdigest(),
            }
        ]
    assert token not in caplog.text and subject not in caplog.text
    assert email is None or email not in caplog.text


@pytest.mark.parametrize(
    "allowlist,hook_claim,allowed",
    [
        ("invited@gmail.com", True, True),
        ("someone-else@gmail.com", True, False),
        # Google's own email_verified sits in user-editable user_metadata: never enough.
        ("invited@gmail.com", "missing", False),
    ],
)
def test_google_sign_in_gets_no_extra_trust(
    monkeypatch: pytest.MonkeyPatch,
    tenant_client: Callable[..., AbstractContextManager[TestClient]],
    provisioning_engine: Engine,
    owned_rows: tuple[list[str], list[UUID]],
    signing_keys: list[SigningKey],
    claims: dict[str, object],
    allowlist: str,
    hook_claim: object,
    allowed: bool,
) -> None:
    """A Supabase session from "Continue with Google" is admitted by the same rules."""
    subject = owned_rows[0][0]
    monkeypatch.setenv("SIGNUP_POLICY", "invite_only")
    monkeypatch.setenv("SIGNUP_ALLOWLIST", allowlist)
    iat = claims["iat"]
    assert isinstance(iat, int)
    claims.update(
        sub=subject,
        email="Invited@gmail.com",
        amr=[{"method": "oauth", "timestamp": iat}],
        app_metadata={"provider": "google", "providers": ["email", "google"]},
        user_metadata={
            "iss": "https://accounts.google.com",
            "sub": "108000000000000000000",
            "email": "Invited@gmail.com",
            "email_verified": True,
            "full_name": "Synthetic Google",
            "provider_id": "108000000000000000000",
        },
    )
    if hook_claim != "missing":
        claims["email_verified"] = hook_claim
    token = signing_keys[0].token(claims)
    with tenant_client() as client:
        response = client.get(
            "/api/v1/me", headers={"Authorization": f"Bearer {token}"}
        )
    assert response.status_code == (200 if allowed else 403)
    if allowed:
        assert response.json()["user"]["display_name"] == "Synthetic Google"
        assert counts(provisioning_engine)[:3] == (1, 1, 1)
    else:
        assert response.json()["error"]["code"] == "not_invited"
        assert counts(provisioning_engine) == (0, 0, 0, 0)


def test_removal_blocks_existing_data_routes_without_deletion_and_reinvite_restores(
    monkeypatch: pytest.MonkeyPatch,
    tenant_client: Callable[..., AbstractContextManager[TestClient]],
    provisioning_engine: Engine,
    owned_rows: tuple[list[str], list[UUID]],
    signing_keys: list[SigningKey],
    claims: dict[str, object],
) -> None:
    subject = owned_rows[0][0]
    monkeypatch.setenv("SIGNUP_POLICY", "invite_only")
    monkeypatch.setenv("SIGNUP_ALLOWLIST", f"sub:{subject}")
    token = signing_keys[0].token({**claims, "sub": subject})
    headers = {"Authorization": f"Bearer {token}"}
    with tenant_client() as client:
        response = client.get("/api/v1/me", headers=headers)
        assert response.status_code == 200
        original = response.json()
        ledger_id = original["ledgers"][0]["id"]
        assert (
            client.get(
                f"/api/v1/ledgers/{ledger_id}/categories", headers=headers
            ).status_code
            == 200
        )
    before = graph_snapshot(provisioning_engine)
    monkeypatch.setenv("SIGNUP_ALLOWLIST", "")
    # A fresh lifespan represents the required operator restart, using the same token.
    with tenant_client() as client:
        base = f"/api/v1/ledgers/{ledger_id}"
        for method, path in [
            ("GET", "/api/v1/me"),
            ("GET", f"{base}/categories"),
            ("POST", f"{base}/categories"),
            ("PATCH", f"{base}/categories/{ledger_id}"),
            ("DELETE", f"{base}/categories/{ledger_id}"),
            ("GET", f"{base}/transactions"),
            ("GET", f"{base}/evidence/files/{ledger_id}/download"),
        ]:
            response = client.request(method, path, headers=headers)
            assert response.status_code == 403
            assert response.json()["error"]["code"] == "not_invited"
    assert graph_snapshot(provisioning_engine) == before
    monkeypatch.setenv("SIGNUP_ALLOWLIST", f"sub:{subject}")
    with tenant_client() as client:
        assert client.get("/api/v1/me", headers=headers).json() == original
        assert (
            client.get(
                f"/api/v1/ledgers/{ledger_id}/categories", headers=headers
            ).status_code
            == 200
        )


def test_denied_request_never_opens_database(
    monkeypatch: pytest.MonkeyPatch,
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    claims: dict[str, object],
) -> None:
    monkeypatch.delenv("SIGNUP_POLICY")
    app = create_app(
        auth_settings=auth_settings,
        auth_transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={"keys": [signing_keys[0].jwk()]})
        ),
    )
    with TestClient(app) as client:

        def forbidden_connect() -> None:
            pytest.fail("denied identity reached the database")

        monkeypatch.setattr(app.state.provisioning_engine, "connect", forbidden_connect)
        response = client.get(
            "/api/v1/me",
            headers={"Authorization": "Bearer " + signing_keys[0].token(claims)},
        )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "not_invited"

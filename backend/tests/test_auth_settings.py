from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.auth.identity import ExternalIdentity
from app.auth.settings import AuthSettings


def configured(**changes: object) -> AuthSettings:
    return AuthSettings.model_validate(
        {
            "provider": "supabase",
            "issuer": "https://auth.example.invalid/auth/v1",
            "audience": "authenticated",
            "jwks_url": "https://auth.example.invalid/auth/v1/.well-known/jwks.json",
            **changes,
        }
    )


def test_settings_defaults_and_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("PROVIDER", "ISSUER", "AUDIENCE", "JWKS_URL"):
        monkeypatch.delenv(f"AUTH_{key}", raising=False)
    with pytest.raises(ValueError):
        AuthSettings.from_environment()
    settings = configured()
    assert settings.allowed_algorithms == frozenset({"ES256", "RS256"})
    assert (settings.clock_skew_seconds, settings.jwks_ttl_seconds) == (30, 300)
    assert settings.jwks_refresh_cooldown_seconds == 30
    assert (settings.jwks_connect_timeout_seconds, settings.jwks_timeout_seconds) == (
        2,
        5,
    )
    for key in ("provider", "issuer", "audience", "jwks_url"):
        monkeypatch.setenv(f"AUTH_{key.upper()}", str(getattr(settings, key)))
    monkeypatch.setenv("AUTH_ALLOWED_ALGORITHMS", "ES256")
    monkeypatch.setenv("AUTH_CLOCK_SKEW_SECONDS", "0")
    assert AuthSettings.from_environment().allowed_algorithms == frozenset({"ES256"})
    assert AuthSettings.from_environment().clock_skew_seconds == 0
    monkeypatch.setenv("AUTH_CLOCK_SKEW_SECONDS", "")
    with pytest.raises(ValueError):
        AuthSettings.from_environment()


@pytest.mark.parametrize(
    "changes",
    [
        {"provider": "other"},
        {"audience": " "},
        {"issuer": "http://host/auth/v1"},
        {"issuer": "https://u:p@host/auth/v1"},
        {"issuer": "https://host/auth/v1?q=x"},
        {"issuer": "https://host/auth/v1#fragment"},
        {"jwks_url": "https://other/auth/v1/.well-known/jwks.json"},
        {"jwks_url": "https://auth.example.invalid/keys"},
        {"allowed_algorithms": frozenset()},
        {"allowed_algorithms": frozenset({"HS256"})},
        {"clock_skew_seconds": -1},
        {"clock_skew_seconds": 61},
        {"clock_skew_seconds": True},
        {"jwks_ttl_seconds": 29},
        {"jwks_ttl_seconds": 601},
        {"jwks_refresh_cooldown_seconds": 4},
        {"jwks_refresh_cooldown_seconds": 61},
        {"jwks_ttl_seconds": 30, "jwks_refresh_cooldown_seconds": 31},
        {"jwks_connect_timeout_seconds": 0},
        {"jwks_timeout_seconds": 11},
        {"jwks_timeout_seconds": 1},
        {"jwks_timeout_seconds": float("nan")},
    ],
)
def test_invalid_settings(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        configured(**changes)


def test_identity_is_bounded_aware_and_immutable() -> None:
    values = {
        "issuer": "issuer",
        "subject": "s" * 255,
        "expires_at": datetime(2030, 1, 1, tzinfo=UTC),
    }
    identity = ExternalIdentity.model_validate(values)
    assert set(identity.model_dump()) == {
        "issuer",
        "subject",
        "expires_at",
        "authenticated_at",
        "assurance_level",
        "email",
        "email_verified",
        "display_name",
    }
    assert identity.email_verified is False
    with pytest.raises(ValidationError):
        identity.subject = "changed"
    invalid: list[dict[str, object]] = [
        {"subject": "s" * 256},
        {"subject": " "},
        {"subject": 1},
        {"expires_at": datetime(2030, 1, 1)},
        {"email": "e" * 321},
        {"email_verified": "true"},
        {"email_verified": 1},
        {"email_verified": None},
        {"display_name": "n" * 256},
        {"claims": {}},
    ]
    for changes in invalid:
        with pytest.raises(ValidationError):
            ExternalIdentity.model_validate({**values, **changes})

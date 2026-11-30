import asyncio
from datetime import UTC

import httpx
import jwt
import pytest
from conftest import SigningKey

from app.auth.identity import AuthenticationError
from app.auth.jwks import JwksCache
from app.auth.settings import AuthSettings
from app.auth.supabase import SupabaseIdentityVerifier


@pytest.mark.parametrize("key_index", [0, 1])
def test_valid_signed_identity_and_metadata(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    claims: dict[str, object],
    key_index: int,
) -> None:
    async def scenario() -> None:
        calls = 0

        def respond(_: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            return httpx.Response(200, json={"keys": [k.jwk() for k in signing_keys]})

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            cache = JwksCache(auth_settings, client)
            verifier = SupabaseIdentityVerifier(auth_settings, cache)
            token = signing_keys[key_index].token(
                {
                    **claims,
                    "sub": " Exact subject ",
                    "email": "email-sentinel",
                    "user_metadata": {"full_name": "Name", "role": "owner"},
                }
            )
            for _ in range(2):
                identity = await verifier.verify(token)
                assert identity.subject == " Exact subject "
                assert identity.issuer == auth_settings.issuer
                assert identity.expires_at.tzinfo == UTC
                assert identity.email == "email-sentinel"
                assert identity.display_name == "Name"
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
            assert calls == 1
            await cache.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "field,value",
    [
        ("iss", "https://other.invalid/auth/v1"),
        ("iss", 1),
        ("aud", "other"),
        ("aud", []),
        ("aud", ["authenticated", 1]),
        ("aud", ["authenticated", ""]),
        ("sub", ""),
        ("sub", " "),
        ("sub", 5),
        ("sub", "x" * 256),
        ("exp", 1893455970),
        ("exp", True),
        ("exp", "1893459600"),
        ("exp", 1893459600.5),
        ("exp", 253402300800),
        ("exp", None),
        ("exp", float("inf")),
        ("exp", float("nan")),
        ("exp", []),
        ("iat", float("inf")),
        ("nbf", float("inf")),
        ("iat", 1893456031),
        ("iat", True),
        ("iat", -1),
        ("iat", None),
        ("nbf", 1893456031),
        ("nbf", "1893456000"),
        ("nbf", None),
        ("role", "service_role"),
        ("role", "anon"),
        ("role", None),
        ("is_anonymous", True),
        ("is_anonymous", "false"),
        ("is_anonymous", 0),
    ],
)
def test_rejects_invalid_claims(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    claims: dict[str, object],
    field: str,
    value: object,
) -> None:
    async def scenario() -> None:
        token = signing_keys[0].token({**claims, field: value})
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda _: httpx.Response(200, json={"keys": [signing_keys[0].jwk()]})
            )
        ) as client:
            cache = JwksCache(auth_settings, client)
            with pytest.raises(AuthenticationError):
                await SupabaseIdentityVerifier(auth_settings, cache).verify(token)
            await cache.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "field", ["iss", "aud", "sub", "exp", "iat", "role", "is_anonymous"]
)
def test_missing_required_claims(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    claims: dict[str, object],
    field: str,
) -> None:
    async def scenario() -> None:
        del claims[field]
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda _: httpx.Response(200, json={"keys": [signing_keys[0].jwk()]})
            )
        ) as client:
            cache = JwksCache(auth_settings, client)
            with pytest.raises(AuthenticationError):
                await SupabaseIdentityVerifier(auth_settings, cache).verify(
                    signing_keys[0].token(claims)
                )
            await cache.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "headers",
    [
        {"kid": ""},
        {"kid": " "},
        {"kid": "x" * 129},
        {"jku": "https://evil.invalid"},
        {"jwk": {}},
        {"x5u": "https://evil.invalid"},
        {"crit": ["unknown"]},
        {"b64": False},
        {"typ": "other"},
    ],
)
def test_header_rejection_never_fetches(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    claims: dict[str, object],
    headers: dict[str, object],
) -> None:
    async def scenario() -> None:
        def unexpected(_: httpx.Request) -> httpx.Response:
            raise AssertionError("preflight must not fetch")

        async with httpx.AsyncClient(
            transport=httpx.MockTransport(unexpected)
        ) as client:
            cache = JwksCache(auth_settings, client)
            with pytest.raises(AuthenticationError):
                await SupabaseIdentityVerifier(auth_settings, cache).verify(
                    signing_keys[0].token(claims, **headers)
                )
            await cache.aclose()

    asyncio.run(scenario())


def test_algorithms_and_bad_signatures_cannot_refresh(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    claims: dict[str, object],
) -> None:
    async def scenario() -> None:
        calls = 0

        def respond(_: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            return httpx.Response(200, json={"keys": [signing_keys[0].jwk()]})

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            cache = JwksCache(auth_settings, client)
            verifier = SupabaseIdentityVerifier(auth_settings, cache)
            for token in (
                "x" * 16385,
                "not.jwt",
                "a.b.",
                jwt.encode(
                    claims, "secret" * 8, algorithm="HS256", headers={"kid": "rsa-a"}
                ),
                jwt.encode(claims, "", algorithm="none"),
            ):
                with pytest.raises(AuthenticationError):
                    await verifier.verify(token)
            assert calls == 0
            token = signing_keys[0].token(claims)
            await verifier.verify(token)
            parts = token.split(".")
            parts[2] = ("A" if parts[2][0] != "A" else "B") + parts[2][1:]
            for _ in range(2):
                with pytest.raises(AuthenticationError):
                    await verifier.verify(".".join(parts))
            assert calls == 1
            await cache.aclose()

    asyncio.run(scenario())


def test_time_boundaries_metadata_fallback_and_expiry_during_wait(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    claims: dict[str, object],
    wall_clock: list[float],
) -> None:
    async def scenario() -> None:
        async def respond(_: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"keys": [signing_keys[0].jwk()]})

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            cache = JwksCache(auth_settings, client)
            verifier = SupabaseIdentityVerifier(auth_settings, cache)
            identity = await verifier.verify(
                signing_keys[0].token(
                    {
                        **claims,
                        "iat": 1893456030,
                        "nbf": 1893456030,
                        "aud": ["other", "authenticated"],
                        "email": {},
                        "user_metadata": {"full_name": " ", "name": "fallback"},
                    }
                )
            )
            assert identity.email is None and identity.display_name == "fallback"
            for changes in (
                {"iat": 1893456000, "exp": 1893456000},
                {"nbf": 1893456001, "exp": 1893456001},
            ):
                with pytest.raises(AuthenticationError):
                    await verifier.verify(signing_keys[0].token({**claims, **changes}))
            await cache.aclose()
        entered, release = asyncio.Event(), asyncio.Event()

        async def delayed(_: httpx.Request) -> httpx.Response:
            entered.set()
            await release.wait()
            return httpx.Response(200, json={"keys": [signing_keys[0].jwk()]})

        async with httpx.AsyncClient(transport=httpx.MockTransport(delayed)) as client:
            cache = JwksCache(auth_settings, client)
            task = asyncio.create_task(
                SupabaseIdentityVerifier(auth_settings, cache).verify(
                    signing_keys[0].token(claims)
                )
            )
            await entered.wait()
            wall_clock[0] += 3630
            release.set()
            with pytest.raises(AuthenticationError):
                await task
            await cache.aclose()

    asyncio.run(scenario())


def test_signed_rotation_and_optional_metadata(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    claims: dict[str, object],
) -> None:
    async def scenario() -> None:
        now = [0.0]
        keys = [signing_keys[0].jwk()]
        calls = 0

        def respond(_: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            return httpx.Response(200, json={"keys": keys})

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            cache = JwksCache(auth_settings, client, monotonic=lambda: now[0])
            verifier = SupabaseIdentityVerifier(auth_settings, cache)
            a, b = [key.token(claims) for key in signing_keys]
            await verifier.verify(a)
            with pytest.raises(AuthenticationError):
                await verifier.verify(b)
            assert calls == 1
            keys.append(signing_keys[1].jwk())
            now[0] = 30
            await verifier.verify(b)
            await verifier.verify(a)
            keys[:] = [signing_keys[1].jwk()]
            now[0] = 330
            await verifier.verify(b)
            with pytest.raises(AuthenticationError):
                await verifier.verify(a)
            assert calls == 3
            metadata: object
            for metadata in (None, [], {}, {"full_name": "x" * 256}, {"full_name": 1}):
                identity = await verifier.verify(
                    signing_keys[1].token(
                        {
                            **claims,
                            "email": "x" * 321,
                            "user_metadata": metadata,
                            "jti": {},
                            "user_id": "ignored",
                            "ledger_id": "ignored",
                        }
                    )
                )
                assert identity.email is None and identity.display_name is None
            await cache.aclose()

    asyncio.run(scenario())

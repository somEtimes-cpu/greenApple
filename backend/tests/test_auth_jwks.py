import asyncio
import gc
import json
import weakref

import httpx
import jwt
import pytest
from conftest import SigningKey
from cryptography.hazmat.primitives.asymmetric import ec, rsa

from app.auth import jwks
from app.auth.identity import AuthenticationError, IdentityProviderUnavailable
from app.auth.jwks import JwksCache
from app.auth.settings import AuthSettings


@pytest.mark.parametrize(
    "body",
    [
        {"keys": []},
        {"keys": [{"kty": "oct"}]},
        {},
        {"keys": [None]},
        {"keys": "bad"},
        {"keys": [{}] * 17},
    ],
)
def test_unusable_jwks_is_provider_failure(
    auth_settings: AuthSettings, body: object
) -> None:
    async def scenario() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, json=body))
        ) as client:
            cache = JwksCache(auth_settings, client)
            with pytest.raises(IdentityProviderUnavailable) as error:
                await cache.get_key("missing")
            assert error.value.retry_after_seconds == 30
            await cache.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(302, headers={"location": "https://evil.invalid"}),
        httpx.Response(429),
        httpx.Response(503),
        httpx.Response(200, content="not json"),
        httpx.Response(200, content='{"keys":[],"keys":[]}'),
        httpx.Response(200, content=" " * 65537),
        httpx.Response(200, headers={"content-encoding": "br"}),
    ],
)
def test_fetch_failure(auth_settings: AuthSettings, response: httpx.Response) -> None:
    async def scenario() -> None:
        calls = 0

        def respond(request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            assert str(request.url) == auth_settings.jwks_url
            assert "authorization" not in request.headers
            return response

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            cache = JwksCache(auth_settings, client)
            for _ in range(2):
                with pytest.raises(IdentityProviderUnavailable):
                    await cache.get_key("missing")
            assert calls == 1
            await cache.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "changes",
    [
        {"alg": "HS256"},
        {"alg": "ES256"},
        {"d": "private"},
        {"n": "bad"},
        {"key_ops": ["sign", "verify"]},
        {"key_ops": "verify"},
        {"kid": " "},
    ],
)
def test_malformed_eligible_keys_fail(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    changes: dict[str, object],
) -> None:
    async def scenario() -> None:
        body = {"keys": [{**signing_keys[0].jwk(), **changes}]}
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, json=body))
        ) as client:
            cache = JwksCache(auth_settings, client)
            with pytest.raises(IdentityProviderUnavailable):
                await cache.get_key("rsa-a")
            await cache.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("ineligible", [False, True])
def test_cache_rotation_and_failure_expiry(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    ineligible: bool,
) -> None:
    async def scenario() -> None:
        now = [0.0]
        calls = 0
        keys = [signing_keys[0].jwk()]

        def respond(_: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            return httpx.Response(200, json={"keys": keys})

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            cache = JwksCache(auth_settings, client, monotonic=lambda: now[0])
            assert (await cache.get_key("rsa-a")).algorithm_name == "RS256"
            now[0] = 29
            with pytest.raises(AuthenticationError):
                await cache.get_key("ec-b")
            assert calls == 1
            keys.append(signing_keys[1].jwk())
            now[0] = 30
            assert (await cache.get_key("ec-b")).algorithm_name == "ES256"
            assert calls == 2
            keys[:] = [signing_keys[1].jwk()]
            now[0] = 330
            with pytest.raises(AuthenticationError):
                await cache.get_key("rsa-a")
            keys[:] = [{"kty": "oct", "kid": "ignored"}] if ineligible else []
            now[0] = 360
            with pytest.raises(IdentityProviderUnavailable):
                await cache.get_key("unknown")
            assert (await cache.get_key("ec-b")).key_id == "ec-b"
            now[0] = 630
            with pytest.raises(IdentityProviderUnavailable):
                await cache.get_key("ec-b")
            assert calls == 5
            await cache.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("kind", ["known", "same-unknown", "different-unknown"])
def test_concurrent_unknown_keys_share_one_attempt(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    kind: str,
) -> None:
    async def scenario() -> None:
        calls = 0
        entered, release = asyncio.Event(), asyncio.Event()

        async def respond(_: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            entered.set()
            await release.wait()
            return httpx.Response(200, json={"keys": [signing_keys[0].jwk()]})

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            cache = JwksCache(auth_settings, client)
            tasks = [
                asyncio.create_task(
                    cache.get_key(
                        "rsa-a"
                        if kind == "known"
                        else "unknown"
                        if kind == "same-unknown"
                        else f"unknown-{i}"
                    )
                )
                for i in range(50)
            ]
            await entered.wait()
            release.set()
            results = await asyncio.gather(*tasks, return_exceptions=True)
            if kind == "known":
                assert all(isinstance(result, jwt.PyJWK) for result in results)
            else:
                assert all(
                    isinstance(result, AuthenticationError) for result in results
                )
            assert calls == 1
            assert (await cache.get_key("rsa-a")).key_id == "rsa-a"
            await cache.aclose()

    asyncio.run(scenario())


def test_waiter_timeout_preserves_inflight_refresh_and_recovers_without_refetch(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def scenario() -> None:
        calls = 0
        entered, release, waiting = asyncio.Event(), asyncio.Event(), asyncio.Event()
        deadlines: list[asyncio.Timeout] = []
        real_timeout = asyncio.timeout

        def capture_timeout(delay: float) -> asyncio.Timeout:
            deadline = real_timeout(delay)
            task = asyncio.current_task()
            if task is not None and task.get_name() == "waiting":
                deadlines.append(deadline)
                waiting.set()
            return deadline

        monkeypatch.setattr(jwks, "timeout", capture_timeout)

        async def respond(_: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            entered.set()
            await release.wait()
            return httpx.Response(200, json={"keys": [signing_keys[0].jwk()]})

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            cache = JwksCache(auth_settings, client)
            leader = asyncio.create_task(cache.get_key("rsa-a"))
            await entered.wait()
            waiter = asyncio.create_task(cache.get_key("rsa-a"), name="waiting")
            await waiting.wait()
            deadlines[0].reschedule(asyncio.get_running_loop().time() - 1)
            with pytest.raises(IdentityProviderUnavailable) as error:
                await waiter
            assert error.value.retry_after_seconds == 1
            assert not leader.done()
            release.set()
            assert (await leader).key_id == "rsa-a"
            assert (await cache.get_key("rsa-a")).key_id == "rsa-a"
            assert calls == 1
            await cache.aclose()

    asyncio.run(scenario())


def test_request_cancellation_does_not_cancel_shared_task(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
) -> None:
    async def scenario() -> None:
        entered, release = asyncio.Event(), asyncio.Event()
        calls = 0

        async def respond(_: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            entered.set()
            await release.wait()
            return httpx.Response(200, json={"keys": [signing_keys[0].jwk()]})

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            cache = JwksCache(auth_settings, client)
            leader = asyncio.create_task(cache.get_key("rsa-a"))
            await entered.wait()
            leader.cancel()
            with pytest.raises(asyncio.CancelledError):
                await leader
            release.set()
            assert (await cache.get_key("rsa-a")).key_id == "rsa-a"
            assert calls == 1
            await cache.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "failure",
    [
        httpx.ConnectError("tls/dns"),
        httpx.ReadTimeout("timeout"),
        RuntimeError("defect"),
        TypeError("defect"),
    ],
)
def test_failure_burst_cooldown_and_recovery(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    failure: Exception,
) -> None:
    async def scenario() -> None:
        now = [0.0]
        calls = 0

        async def respond(_: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            if calls == 1:
                raise failure
            return httpx.Response(200, json={"keys": [signing_keys[0].jwk()]})

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            cache = JwksCache(auth_settings, client, monotonic=lambda: now[0])
            results = await asyncio.gather(
                *(cache.get_key("rsa-a") for _ in range(50)), return_exceptions=True
            )
            expected = (
                IdentityProviderUnavailable
                if isinstance(failure, httpx.HTTPError)
                else type(failure)
            )
            assert all(isinstance(result, expected) for result in results)
            assert calls == 1
            now[0] = 29
            with pytest.raises(IdentityProviderUnavailable) as error:
                await cache.get_key("rsa-a")
            assert error.value.retry_after_seconds == 1
            now[0] = 30
            assert (await cache.get_key("rsa-a")).key_id == "rsa-a"
            assert calls == 2
            await cache.aclose()

    asyncio.run(scenario())


def test_shutdown_cancels_refresh_and_propagates_to_waiters(
    auth_settings: AuthSettings,
) -> None:
    async def scenario() -> None:
        entered, cancelled = asyncio.Event(), asyncio.Event()

        async def respond(_: httpx.Request) -> httpx.Response:
            entered.set()
            try:
                await asyncio.Future[None]()
            finally:
                cancelled.set()
            raise AssertionError("unreachable")

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            cache = JwksCache(auth_settings, client)
            waiter = asyncio.create_task(cache.get_key("rsa-a"))
            await entered.wait()
            await cache.aclose()
            assert cancelled.is_set()
            with pytest.raises(asyncio.CancelledError):
                await waiter
            with pytest.raises(IdentityProviderUnavailable):
                await cache.get_key("rsa-a")

    asyncio.run(scenario())


def test_fetch_deadline_is_shared_with_later_waiter(
    auth_settings: AuthSettings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def scenario() -> None:
        entered = asyncio.Event()
        deadlines: list[asyncio.Timeout] = []
        unexpected: list[object] = []
        real_timeout = asyncio.timeout

        def capture(delay: float) -> asyncio.Timeout:
            result = real_timeout(delay)
            task = asyncio.current_task()
            if task is not None and task.get_name() == "jwks-refresh":
                deadlines.append(result)
            return result

        monkeypatch.setattr(jwks, "timeout", capture)

        async def respond(_: httpx.Request) -> httpx.Response:
            entered.set()
            await asyncio.Future[None]()
            raise AssertionError("unreachable")

        loop = asyncio.get_running_loop()
        loop.set_exception_handler(lambda _, context: unexpected.append(context))
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            cache = JwksCache(auth_settings, client)
            waiter = asyncio.create_task(cache.get_key("rsa-a"))
            await entered.wait()
            waiter.cancel()
            with pytest.raises(asyncio.CancelledError):
                await waiter
            deadlines[0].reschedule(loop.time() - 1)
            with pytest.raises(IdentityProviderUnavailable):
                await cache.get_key("rsa-a")
            assert unexpected == []
            await cache.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("unexpected_failure", [False, True])
def test_abandoned_refresh_failure_is_observed_and_recovers(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    unexpected_failure: bool,
) -> None:
    async def scenario() -> None:
        now = [0.0]
        calls = 0
        entered, release, completed = asyncio.Event(), asyncio.Event(), asyncio.Event()
        unobserved: list[object] = []
        refresh_ref: weakref.ReferenceType[asyncio.Task[object]] | None = None

        async def respond(_: httpx.Request) -> httpx.Response:
            nonlocal calls, refresh_ref
            calls += 1
            if calls == 1:
                current = asyncio.current_task()
                assert current is not None
                refresh_ref = weakref.ref(current)
                entered.set()
                await release.wait()
                completed.set()
                if unexpected_failure:
                    raise RuntimeError("synthetic defect")
                raise httpx.ConnectError("synthetic provider outage")
            return httpx.Response(200, json={"keys": [signing_keys[0].jwk()]})

        loop = asyncio.get_running_loop()
        loop.set_exception_handler(lambda _, context: unobserved.append(context))
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            cache = JwksCache(auth_settings, client, monotonic=lambda: now[0])
            waiter = asyncio.create_task(cache.get_key("rsa-a"))
            await entered.wait()
            waiter.cancel()
            with pytest.raises(asyncio.CancelledError):
                await waiter
            del waiter
            release.set()
            await completed.wait()
            # Drain completion callbacks without awaiting/retrieving the refresh.
            checkpoint: asyncio.Future[None] = loop.create_future()
            loop.call_soon(checkpoint.set_result, None)
            await checkpoint
            gc.collect()
            assert refresh_ref is not None and refresh_ref() is None
            assert unobserved == []
            now[0] = 29
            with pytest.raises(IdentityProviderUnavailable) as error:
                await cache.get_key("rsa-a")
            assert error.value.retry_after_seconds == 1 and calls == 1
            now[0] = 30
            assert (await cache.get_key("rsa-a")).key_id == "rsa-a"
            assert calls == 2
            await cache.aclose()

    asyncio.run(scenario())


def test_fresh_key_during_refresh_and_ttl_from_completion(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
) -> None:
    async def scenario() -> None:
        now = [0.0]
        entered, release = asyncio.Event(), asyncio.Event()
        calls = 0

        async def respond(_: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            if calls == 1:
                now[0] = 100
            else:
                entered.set()
                await release.wait()
            return httpx.Response(200, json={"keys": [k.jwk() for k in signing_keys]})

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            cache = JwksCache(auth_settings, client, monotonic=lambda: now[0])
            await cache.get_key("rsa-a")
            now[0] = 399
            await cache.get_key("rsa-a")
            assert calls == 1
            unknown = asyncio.create_task(cache.get_key("unknown"))
            await entered.wait()
            assert (await cache.get_key("rsa-a")).key_id == "rsa-a"
            release.set()
            with pytest.raises(AuthenticationError):
                await unknown
            await cache.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "mode",
    [
        "duplicate",
        "small-rsa",
        "wrong-curve",
        "encryption",
        "infer-alg",
        "mixed",
        "key-ops",
    ],
)
def test_jwk_selection_policy(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    mode: str,
) -> None:
    keys = [signing_keys[0].jwk()]
    if mode == "duplicate":
        keys.append(signing_keys[0].jwk())
    elif mode == "small-rsa":
        keys = [
            {
                **json.loads(
                    jwt.algorithms.RSAAlgorithm.to_jwk(
                        rsa.generate_private_key(65537, 1024).public_key()
                    )
                ),
                "kid": "rsa-a",
            }
        ]
    elif mode == "wrong-curve":
        keys = [
            {
                **json.loads(
                    jwt.algorithms.ECAlgorithm.to_jwk(
                        ec.generate_private_key(ec.SECP384R1()).public_key()
                    )
                ),
                "kid": "rsa-a",
            }
        ]
    elif mode == "encryption":
        keys[0]["use"] = "enc"
    elif mode == "infer-alg":
        del keys[0]["alg"]
    elif mode == "mixed":
        keys.extend([{"kty": "oct"}, {"kty": "RSA", "use": "enc"}])
    else:
        keys[0]["key_ops"] = ["verify"]

    async def scenario() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda _: httpx.Response(200, json={"keys": keys})
            )
        ) as client:
            cache = JwksCache(auth_settings, client)
            if mode in {"infer-alg", "mixed", "key-ops"}:
                assert (await cache.get_key("rsa-a")).algorithm_name == "RS256"
            else:
                with pytest.raises(IdentityProviderUnavailable):
                    await cache.get_key("rsa-a")
            await cache.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "operations",
    [
        ["encrypt", "encrypt"],
        ["encrypt", "verify"],
        ["encrypt", "sign"],
        ["encrypt", "unknown"],
        ["encrypt", {}],
        [],
        "encrypt",
    ],
)
def test_malformed_or_signing_operations_are_not_ignored(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    operations: object,
) -> None:
    async def scenario() -> None:
        candidate = {**signing_keys[0].jwk(), "kid": "candidate", "key_ops": operations}
        del candidate["use"]
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda _: httpx.Response(
                    200, json={"keys": [signing_keys[0].jwk(), candidate]}
                )
            )
        ) as client:
            cache = JwksCache(auth_settings, client)
            with pytest.raises(IdentityProviderUnavailable):
                await cache.get_key("rsa-a")
            await cache.aclose()

    asyncio.run(scenario())


def test_encryption_operations_only_is_still_provider_failure(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
) -> None:
    async def scenario() -> None:
        key = {**signing_keys[0].jwk(), "key_ops": ["encrypt"]}
        del key["use"]
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda _: httpx.Response(200, json={"keys": [key]})
            )
        ) as client:
            cache = JwksCache(auth_settings, client)
            with pytest.raises(IdentityProviderUnavailable):
                await cache.get_key("rsa-a")
            await cache.aclose()

    asyncio.run(scenario())

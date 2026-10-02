from dataclasses import FrozenInstanceError, fields
from urllib.parse import unquote
from uuid import uuid4

import httpx
import pytest
from tenant_support import (
    Tenant,
    TenantPair,
    assert_api_error,
    assert_exact_ids,
    assert_insufficient_role,
    assert_no_foreign_ids,
    assert_no_private_values,
    assert_private_not_found,
    assert_same_private_not_found,
    assert_valid_access,
    auth_headers,
    ledger_path,
)


def test_tenant_records_are_immutable_and_not_permissions() -> None:
    tenant = Tenant("private-subject", uuid4(), uuid4())
    pair = TenantPair(tenant, tenant, None)
    assert {field.name for field in fields(tenant)} == {
        "subject",
        "user_id",
        "ledger_id",
    }
    assert {field.name for field in fields(pair)} == {"a", "b", "shared_ledger_id"}
    with pytest.raises(FrozenInstanceError):
        tenant.subject = "changed"  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        pair.shared_ledger_id = uuid4()  # type: ignore[misc]
    for value in (tenant.subject, str(tenant.user_id), str(tenant.ledger_id)):
        assert value not in repr(tenant) + repr(pair)


def test_success_assertion_has_no_cache_policy() -> None:
    for headers in (
        {},
        {"Cache-Control": "no-store"},
        {"Cache-Control": "private, max-age=30"},
    ):
        assert_valid_access(
            httpx.Response(200, json={}, headers=headers), expected_status=200
        )
    for response, expected in [
        (httpx.Response(201), 200),
        (httpx.Response(404), 404),
        (httpx.Response(200, headers={"WWW-Authenticate": "Bearer"}), 200),
    ]:
        with pytest.raises(AssertionError):
            assert_valid_access(response, expected_status=expected)
    response = httpx.Response(200)
    assert_valid_access(response, expected_status=200)
    with pytest.raises(AssertionError):
        assert response.headers.get("cache-control") == "no-store"


@pytest.mark.parametrize(
    "status,code,message,challenge,retry",
    [
        (
            400,
            "invalid_request",
            "Authentication required or invalid.",
            'Bearer error="invalid_request"',
            None,
        ),
        (
            401,
            "authentication_required",
            "Authentication required or invalid.",
            "Bearer",
            None,
        ),
        (
            401,
            "invalid_token",
            "Authentication required or invalid.",
            'Bearer error="invalid_token"',
            None,
        ),
        (
            403,
            "insufficient_ledger_role",
            "Insufficient ledger permission.",
            None,
            None,
        ),
        (404, "not_found", "Not found.", None, None),
        (503, "authorization_unavailable", "Authorization unavailable.", None, "1"),
        (
            503,
            "identity_provider_unavailable",
            "Identity verification unavailable.",
            None,
            "30",
        ),
    ],
)
def test_error_assertions_are_exact(
    status: int, code: str, message: str, challenge: str | None, retry: str | None
) -> None:
    body = {"error": {"code": code, "message": message, "details": {}}}
    headers = {"Cache-Control": "no-store"}
    if challenge is not None:
        headers["WWW-Authenticate"] = challenge
    if retry is not None:
        headers["Retry-After"] = retry
    response = httpx.Response(status, json=body, headers=headers)
    kwargs = {
        "status": status,
        "code": code,
        "message": message,
        "challenge": challenge,
        "retry_after": retry,
    }
    assert_api_error(response, **kwargs)  # type: ignore[arg-type]
    variants = [
        httpx.Response(200, json=body, headers=headers),
        httpx.Response(
            status, json={"error": {**body["error"], "code": "wrong"}}, headers=headers
        ),
        httpx.Response(
            status,
            json={"error": {**body["error"], "message": "wrong"}},
            headers=headers,
        ),
        httpx.Response(
            status,
            json={"error": {**body["error"], "details": {"role": "owner"}}},
            headers=headers,
        ),
        httpx.Response(status, json={**body, "private": "sentinel"}, headers=headers),
        httpx.Response(
            status, json=body, headers={**headers, "Cache-Control": "public"}
        ),
        httpx.Response(
            status, json=body, headers={**headers, "Content-Type": "text/plain"}
        ),
        httpx.Response(
            status, json=body, headers={**headers, "WWW-Authenticate": "wrong"}
        ),
        httpx.Response(status, json=body, headers={**headers, "Retry-After": "wrong"}),
    ]
    for bad in variants:
        with pytest.raises(AssertionError):
            assert_api_error(bad, **kwargs)  # type: ignore[arg-type]
    missing = httpx.Response(
        status,
        json=body,
        headers={
            key: value for key, value in headers.items() if key != "Cache-Control"
        },
    )
    with pytest.raises(AssertionError):
        assert_api_error(missing, **kwargs)  # type: ignore[arg-type]
    if status == 404:
        assert_private_not_found(response)
        formatted = httpx.Response(
            404,
            text=(
                ' { "error": {"message":"Not found.", '
                '"details":{}, "code":"not_found"} } '
            ),
            headers={
                **headers,
                "Content-Type": "application/json",
                "Date": "different",
            },
        )
        assert_same_private_not_found(response, formatted)
        with pytest.raises(AssertionError):
            assert_same_private_not_found(response, variants[2])
    if status == 403:
        assert_insufficient_role(response)


def test_id_assertions_reject_extra_duplicate_and_nested_foreign_ids() -> None:
    own, foreign = uuid4(), uuid4()
    assert_exact_ids([str(own).upper()], expected=[own])
    assert_exact_ids([own], expected=[str(own)])
    for actual in ([own, foreign], [own, own], [], ["not-an-id"]):
        with pytest.raises(AssertionError) as error:
            assert_exact_ids(actual, expected=[own])
        assert str(own) not in str(error.value)
    representations = [
        str(foreign),
        str(foreign).upper(),
        foreign.hex,
        "{" + str(foreign) + "}",
        foreign.urn,
        foreign.urn.upper(),
        " " + str(foreign) + " ",
    ]
    for value in representations:
        for payload in ({"items": [{"child": value}]}, {value: ["safe"]}):
            with pytest.raises(AssertionError) as error:
                assert_no_foreign_ids(payload, forbidden=[foreign])
            assert str(foreign) not in str(error.value)
    assert_no_foreign_ids(
        {"own": str(own), "values": [None, 42, True]}, forbidden=[foreign]
    )
    assert_no_foreign_ids(
        {
            "url": "https://example.invalid/items/" + str(foreign),
            "text": "ID=" + str(foreign),
        },
        forbidden=[foreign],
    )


@pytest.mark.parametrize("surface", ["nested", "header", "key", "escaped"])
def test_privacy_failure_does_not_echo_forbidden_values(surface: str) -> None:
    sentinel = "private-sentinel"
    response = httpx.Response(404, json={"nested": [{"value": sentinel}]})
    if surface == "header":
        response = httpx.Response(404, json={}, headers={"X-Private": sentinel})
    elif surface == "key":
        response = httpx.Response(404, json={sentinel: None})
    elif surface == "escaped":
        response = httpx.Response(404, text='{"value":"private-\\u0073entinel"}')
    with pytest.raises(AssertionError) as error:
        assert_no_private_values(response, forbidden=[sentinel])
    assert sentinel not in str(error.value)
    assert_no_private_values(
        httpx.Response(200, json={"value": "safe"}), forbidden=[sentinel]
    )


def test_path_helper_preserves_target_selection() -> None:
    for target in (uuid4(), uuid4(), "bad hex", "x' OR 1=1 --", "x/y", "../other"):
        path = ledger_path(target, "viewer", prefix="/_test/ledgers")
        selected = path.removeprefix("/_test/ledgers/").removesuffix("/viewer")
        assert "/" not in selected and unquote(selected) == str(target)
    assert ledger_path("target", "items") == "/api/v1/ledgers/target/items"
    assert auth_headers("synthetic-token") == {
        "Authorization": "Bearer synthetic-token"
    }

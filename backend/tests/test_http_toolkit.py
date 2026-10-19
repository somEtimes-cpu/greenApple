"""Compatibility checks for shared transport policies, independent of resource IO."""

import asyncio
from typing import Literal
from uuid import UUID

import pytest
from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict

from app.evidence_http import _ERROR_MAP as EVIDENCE_ERRORS
from app.http.errors import ApiError, api_error_response, mapped_error
from app.http.inputs import (
    no_query,
    parse_json_body,
    parse_model_json,
    path_uuid,
    query_values,
    read_json_body,
)
from app.transaction_http import TRANSACTION_ERRORS

INVALID = (422, "validation_error", "Invalid request.")
TOO_LARGE = (413, "request_body_too_large", "Request too large.")


class Input(BaseModel):
    model_config = ConfigDict(strict=True)
    value: str | int


@pytest.mark.parametrize("status", [404, 503])
def test_fixed_error_envelope_and_cache_headers(status: int) -> None:
    response = asyncio.run(
        api_error_response(
            Request({"type": "http"}), ApiError(status, "fixed", "Fixed message.")
        )
    )
    assert response.body == (
        b'{"error":{"code":"fixed","message":"Fixed message.","details":{}}}'
    )
    assert response.status_code == status
    assert response.headers["cache-control"] == "no-store"
    assert response.headers.get("retry-after") == ("1" if status == 503 else None)


@pytest.mark.parametrize("numbers", ["allow", "reject"])
@pytest.mark.parametrize("raw", [b'{"value":"a","value":"b"}', b'{"value":NaN}'])
def test_duplicate_keys_and_non_json_constants_stay_invalid(
    raw: bytes, numbers: Literal["allow", "reject"]
) -> None:
    with pytest.raises(ApiError) as caught:
        parse_json_body(raw, Input.model_validate, invalid=INVALID, numbers=numbers)
    assert caught.value.status_code == 422


def test_numeric_and_native_json_policies_remain_distinct() -> None:
    raw = b'{"value":1}'
    assert (
        parse_json_body(
            raw, Input.model_validate, invalid=INVALID, numbers="allow"
        ).value
        == 1
    )
    with pytest.raises(ApiError):
        parse_json_body(raw, Input.model_validate, invalid=INVALID)
    assert (
        parse_model_json(
            b'{"value":"first","value":"last"}', Input, invalid=INVALID
        ).value
        == "last"
    )


@pytest.mark.parametrize("strict", [True, False])
def test_header_policy_preserves_legacy_acceptance(strict: bool) -> None:
    consumed: list[bool] = []

    async def receive() -> dict[str, object]:
        consumed.append(True)
        return {"type": "http.request", "body": b"{}", "more_body": False}

    request = Request(
        {
            "type": "http",
            "headers": [
                (b"content-type", b"application/json; ignored=legacy"),
                (b"content-length", b"invalid"),
            ],
        },
        receive,
    )
    operation = read_json_body(
        request,
        max_bytes=4096,
        invalid=INVALID,
        too_large=TOO_LARGE,
        strict_headers=strict,
    )
    if strict:
        with pytest.raises(ApiError) as caught:
            asyncio.run(operation)
        assert caught.value.status_code == 415
        assert not consumed
    else:
        assert asyncio.run(operation) == b"{}"
        assert consumed == [True]


def test_query_policy_preserves_raw_empty_distinction() -> None:
    request = Request({"type": "http", "query_string": b"&&"})
    assert query_values(request, set(), invalid=INVALID) == {}
    with pytest.raises(ApiError):
        no_query(request, invalid=INVALID)
    for query in (b"month=a&month=b", b"other=a"):
        request = Request({"type": "http", "query_string": query})
        with pytest.raises(ApiError):
            query_values(request, {"month"}, invalid=INVALID)


def test_uuid_policy_preserves_legacy_hyphen_positions() -> None:
    raw = "123456781234123412341234567890ab----"
    assert path_uuid(raw, canonical=False) == UUID(raw)
    with pytest.raises(ApiError) as caught:
        path_uuid(raw)
    assert caught.value.status_code == 404


def test_evidence_preserves_http_exceptions_from_session_operations() -> None:
    error = HTTPException(418, "Fixed error")
    with pytest.raises(HTTPException) as caught:
        mapped_error(error, EVIDENCE_ERRORS)
    assert caught.value is error
    assert mapped_error(error, TRANSACTION_ERRORS).status_code == 500

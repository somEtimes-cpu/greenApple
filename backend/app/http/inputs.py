"""Bound authorized input while preserving each existing wire parsing policy."""

import json
import re
from collections.abc import Callable, Set
from typing import Any, Literal
from uuid import UUID

from fastapi import Request
from pydantic import BaseModel, ValidationError

from app.http.errors import NOT_FOUND, ApiError, ErrorSpec

UUID_PATTERN = (
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)


def path_uuid(value: object, *, canonical: bool = True) -> UUID:
    """Hide malformed identifiers behind the same response as absent resources."""
    try:
        if not isinstance(value, str):
            raise ValueError
        if canonical:
            if re.fullmatch(UUID_PATTERN, value) is None:
                raise ValueError
        elif len(value) != 36:
            raise ValueError
        return UUID(value)
    except ValueError:
        raise ApiError(*NOT_FOUND) from None


def query_values(
    request: Request,
    allowed: Set[str],
    *,
    invalid: ErrorSpec,
    max_bytes: int | None = None,
    repeatable: Set[str] = frozenset(),
) -> dict[str, str]:
    """Reject unknown/scalar duplicates; callers parse declared repeated fields."""
    if (
        max_bytes is not None
        and len(request.scope.get("query_string", b"")) > max_bytes
    ):
        raise ApiError(*invalid)
    pairs = request.query_params.multi_items()
    values = dict(pairs)
    scalar_keys = [key for key, _ in pairs if key not in repeatable]
    if len(scalar_keys) != len(set(scalar_keys)) or values.keys() - allowed:
        raise ApiError(*invalid)
    return values


def no_query(request: Request, *, invalid: ErrorSpec) -> None:
    """Preserve routes that reject even an otherwise empty raw query string."""
    if request.scope.get("query_string", b""):
        raise ApiError(*invalid)


async def read_empty_body(request: Request, *, invalid: ErrorSpec) -> None:
    """Stop at the first body chunk when the action accepts no payload."""
    async for chunk in request.stream():
        if chunk:
            raise ApiError(*invalid)


async def read_json_body(
    request: Request,
    *,
    max_bytes: int,
    invalid: ErrorSpec,
    too_large: ErrorSpec,
    strict_headers: bool = True,
) -> bytes:
    """Treat headers only as early rejection hints; enforce the streamed byte cap."""
    if strict_headers:
        media = request.headers.getlist("content-type")
        encoding = request.headers.getlist("content-encoding")
        valid = (
            len(media) == 1
            and re.fullmatch(
                r'application/json(?:\s*;\s*charset\s*=\s*(?:utf-8|"utf-8"))?',
                media[0].strip(),
                flags=re.IGNORECASE,
            )
            is not None
            and len(encoding) <= 1
            and (not encoding or encoding[0].strip().lower() == "identity")
        )
    else:
        media_type = (
            request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        )
        encoding_value = (
            request.headers.get("content-encoding", "identity").strip().lower()
        )
        valid = media_type == "application/json" and encoding_value == "identity"
    if not valid:
        raise ApiError(415, "unsupported_media_type", "JSON content required.")

    if strict_headers:
        lengths = request.headers.getlist("content-length")
        if len(lengths) > 1:
            raise ApiError(*invalid)
        if lengths:
            declared = lengths[0]
            if (
                not 1 <= len(declared) <= 20
                or re.fullmatch(r"[0-9]+", declared) is None
            ):
                raise ApiError(*invalid)
            if int(declared) > max_bytes:
                raise ApiError(*too_large)
    else:
        legacy_length = request.headers.get("content-length")
        digits = legacy_length.lstrip("0") if legacy_length is not None else ""
        if (
            legacy_length is not None
            and re.fullmatch(r"[0-9]+", legacy_length)
            and (
                len(digits) > len(str(max_bytes))
                or (digits and int(digits) > max_bytes)
            )
        ):
            raise ApiError(*too_large)
    return await read_body(request, max_bytes=max_bytes, too_large=too_large)


async def read_body(request: Request, *, max_bytes: int, too_large: ErrorSpec) -> bytes:
    """Bound memory and stop consuming as soon as input exceeds its cap."""
    body = bytearray()
    async for chunk in request.stream():
        if len(chunk) > max_bytes - len(body):
            raise ApiError(*too_large)
        body.extend(chunk)
    return bytes(body)


def _pairs(entries: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in entries:
        if key in result:
            raise ValueError("Duplicate JSON field")
        result[key] = value
    return result


def _no_number(raw: str) -> Any:
    raise ValueError("JSON number is not accepted")


def parse_json_body[T](
    raw: bytes,
    validate: Callable[[Any], T],
    *,
    invalid: ErrorSpec,
    numbers: Literal["allow", "reject"] = "reject",
) -> T:
    """Check duplicate and numeric policies before validation can coerce tokens."""
    try:
        values = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_pairs,
            parse_int=_no_number if numbers == "reject" else int,
            parse_float=_no_number if numbers == "reject" else float,
            parse_constant=_no_number,
        )
    except (ValueError, RecursionError):
        raise ApiError(*invalid) from None
    try:
        return validate(values)
    except (ValueError, TypeError, RecursionError, OverflowError) as error:
        if numbers == "allow" and not isinstance(error, ValidationError):
            raise
        raise ApiError(*invalid) from None


def parse_model_json[T: BaseModel](
    raw: bytes, model: type[T], *, invalid: ErrorSpec
) -> T:
    """Preserve native JSON validation after authorization and size checks."""
    try:
        return model.model_validate_json(raw)
    except ValidationError:
        raise ApiError(*invalid) from None

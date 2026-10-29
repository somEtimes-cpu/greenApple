"""Strict boundary for the alpha Decisions API; never chat completions."""

import asyncio
import json
import os
import re
from datetime import datetime
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation, localcontext
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, SecretStr

from app.ai.gemini_client import silence_sdk_logs

TIMEOUT_SECONDS = 10
MAX_RESPONSE_BYTES = 65536


class DecisionError(Exception):
    def __init__(self) -> None:
        super().__init__("decision_shadow_failed")


class DecisionUnavailable(DecisionError):
    """Only transient errors may be retried by the shadow job."""


class DecisionSettings(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, hide_input_in_errors=True)
    endpoint: str
    api_key: SecretStr
    model: str

    @classmethod
    def from_environment(cls) -> Self | None:
        try:
            flag = os.environ.get("DECISION1_SHADOW") or "off"
            if flag == "off":
                return None
            if flag != "on":
                raise ValueError
            endpoint = os.environ["DECISION1_ENDPOINT"].rstrip("/")
            key = os.environ["DECISION1_API_KEY"]
            model = os.environ["DECISION1_MODEL"]
            url = urlsplit(endpoint)
            if (
                url.scheme != "https"
                or not url.hostname
                or url.username is not None
                or url.password is not None
                or url.query
                or url.fragment
                or any(c.isspace() for c in endpoint + key)
                or not key
                or len(endpoint) > 2048
                or len(model) > 150
                or "latest" in model.lower()
                or not re.fullmatch(r"[a-z0-9-]+/[a-z0-9-]+-\d{8}", model)
            ):
                raise ValueError
            datetime.strptime(model[-8:], "%Y%m%d")
            return cls(endpoint=endpoint, api_key=SecretStr(key), model=model)
        except (KeyError, ValueError):
            raise ValueError("Invalid Decision-1 configuration") from None


class _WireModel(BaseModel):
    model_config = ConfigDict(
        strict=True, extra="forbid", hide_input_in_errors=True, frozen=True
    )

    def __repr__(self) -> str:
        return "<private Decision-1 data>"


def _number(value: object) -> Decimal:
    if type(value) is int:
        return Decimal(value)
    if not isinstance(value, Decimal):
        raise ValueError("Invalid number")
    return value


_STORED_PLACES = Decimal(1).scaleb(-18)


def _measured(value: object) -> Decimal:
    """Round model measurements to the 18 places NUMERIC stores; the live API
    returns probabilities such as 0.0003793385913070480 with more places."""
    number = _number(value)
    if not number.is_finite():
        raise ValueError("Invalid number")
    try:
        return number.quantize(_STORED_PLACES, rounding=ROUND_HALF_EVEN)
    except InvalidOperation:
        raise ValueError("Invalid number") from None


Probability = Annotated[
    Decimal,
    BeforeValidator(_measured),
    Field(ge=0, le=1, allow_inf_nan=False, max_digits=19, decimal_places=18),
]
Cost = Annotated[
    Decimal,
    BeforeValidator(_measured),
    Field(ge=0, lt=1000000, allow_inf_nan=False, max_digits=24, decimal_places=18),
]
TokenCount = Annotated[int, Field(ge=0, le=2147483647)]


class ChoiceAnswer(_WireModel):
    type: Literal["choice"]
    choice: str = Field(pattern=r"^c[0-9]{1,2}$")
    probabilities: dict[str, Probability] = Field(min_length=2, max_length=50)
    confidence: Probability


class Answers(_WireModel):
    category: ChoiceAnswer


class Usage(_WireModel):
    input_tokens: TokenCount
    output_tokens: TokenCount
    cost: Cost


class DecisionResponse(_WireModel):
    model: str = Field(min_length=1, max_length=150)
    answers: Answers
    usage: Usage
    id: str = Field(min_length=1, max_length=255)
    provider: str = Field(min_length=1, max_length=100)


class DecisionState(_WireModel):
    merchant: str = Field(default="", max_length=512)
    items: str | None = Field(default=None, max_length=16384)


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError
        result[key] = value
    return result


class DecisionClient:
    def __init__(
        self,
        settings: DecisionSettings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings
        self.transport = transport
        silence_sdk_logs()

    async def decide(
        self, *, state: DecisionState, criteria: dict[str, str]
    ) -> DecisionResponse:
        try:
            if (
                not 2 <= len(criteria) <= 50
                or list(criteria) != [f"c{i}" for i in range(len(criteria))]
                or any(not v or len(v) > 255 for v in criteria.values())
            ):
                raise DecisionError
            payload = {
                "model": self.settings.model,
                "state": state.model_dump(exclude_none=True),
                "questions": {
                    "category": {
                        "type": "choice",
                        "instructions": (
                            "Which spending category best fits this purchase?"
                        ),
                        "criteria": criteria,
                    }
                },
            }
            async with (
                asyncio.timeout(TIMEOUT_SECONDS),
                httpx.AsyncClient(
                    timeout=TIMEOUT_SECONDS,
                    follow_redirects=False,
                    trust_env=False,
                    transport=self.transport,
                ) as client,
            ):
                async with client.stream(
                    "POST",
                    self.settings.endpoint + "/alpha/decisions",
                    headers={
                        "Accept-Encoding": "identity",
                        "Authorization": "Bearer "
                        + self.settings.api_key.get_secret_value(),
                    },
                    json=payload,
                ) as response:
                    if (
                        response.status_code in {408, 429}
                        or response.status_code >= 500
                    ):
                        raise DecisionUnavailable
                    if response.status_code != 200:
                        raise DecisionError
                    if (
                        response.headers.get("Content-Encoding", "identity").lower()
                        != "identity"
                    ):
                        raise DecisionError
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body.extend(chunk)
                        if len(body) > MAX_RESPONSE_BYTES:
                            raise DecisionError
            result = DecisionResponse.model_validate(
                json.loads(body, parse_float=Decimal, object_pairs_hook=_unique_object)
            )
            answer = result.answers.category
            with localcontext() as context:
                context.prec = 50
                valid_sum = abs(
                    sum(answer.probabilities.values(), Decimal(0)) - 1
                ) <= Decimal("0.001")
            if (
                result.model != self.settings.model
                or answer.choice not in criteria
                or set(answer.probabilities) != set(criteria)
                or not valid_sum
                or answer.probabilities[answer.choice]
                != max(answer.probabilities.values())
            ):
                raise DecisionError
            return result
        except (httpx.TransportError, TimeoutError, DecisionUnavailable):
            raise DecisionUnavailable from None
        except Exception:
            raise DecisionError from None

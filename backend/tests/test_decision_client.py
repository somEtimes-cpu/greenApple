"""Offline alpha wire contract; all transport uses synthetic MockTransport."""

import asyncio
import copy
import gzip
import json
import logging
import traceback
from decimal import Decimal
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from app.decision_shadow import client as module
from app.decision_shadow.client import (
    DecisionClient,
    DecisionError,
    DecisionSettings,
    DecisionState,
    DecisionUnavailable,
)

MODEL = "microsoft/microsoft-decision-1-20261009"
SETTINGS = DecisionSettings(
    endpoint="https://decision.example.invalid/api",
    api_key=SecretStr("SYNTHETIC_SECRET"),
    model=MODEL,
)
CRITERIA = {"c0": "Food", "c1": "Grocery"}


def response() -> dict[str, Any]:
    return {
        "model": MODEL,
        "answers": {
            "category": {
                "type": "choice",
                "choice": "c1",
                "probabilities": {"c0": 0.0021, "c1": 0.9979},
                "confidence": 0.9969,
            }
        },
        "usage": {"input_tokens": 112, "output_tokens": 1, "cost": 0.000004704},
        "id": "gen-dec-synthetic",
        "provider": "Azure",
    }


def test_request_shape_and_exact_response(monkeypatch: pytest.MonkeyPatch) -> None:
    requests = []

    def transport(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.method == "POST"
        assert str(request.url) == SETTINGS.endpoint + "/alpha/decisions"
        assert request.headers["Authorization"] == "Bearer SYNTHETIC_SECRET"
        assert request.headers["Content-Type"] == "application/json"
        assert request.headers["Accept-Encoding"] == "identity"
        assert request.extensions["timeout"] == dict.fromkeys(
            ("connect", "read", "write", "pool"), 10
        )
        assert json.loads(request.content) == {
            "model": MODEL,
            "state": {"merchant": "Synthetic Shop", "items": "apples"},
            "questions": {
                "category": {
                    "type": "choice",
                    "instructions": "Which spending category best fits this purchase?",
                    "criteria": CRITERIA,
                }
            },
        }
        return httpx.Response(200, json=response())

    monkeypatch.setenv("HTTPS_PROXY", "http://unreachable.invalid:1")
    result = asyncio.run(
        DecisionClient(SETTINGS, transport=httpx.MockTransport(transport)).decide(
            state=DecisionState(merchant="Synthetic Shop", items="apples"),
            criteria=CRITERIA,
        )
    )
    assert len(requests) == 1
    assert result.answers.category.probabilities["c1"] == Decimal("0.9979")
    assert result.answers.category.confidence == Decimal("0.9969")
    assert result.usage.cost == Decimal("0.000004704")


@pytest.mark.parametrize(
    "drift",
    [
        "missing",
        "unknown_choice",
        "sum",
        "extra_key",
        "missing_key",
        "extra_top",
        "extra_answer",
        "wrong_type",
        "string_probability",
        "boolean_probability",
        "nan",
        "negative",
        "confidence",
        "tokens",
        "cost",
        "model",
        "not_top",
    ],
)
def test_strict_alpha_response_drift(drift: str) -> None:
    value = copy.deepcopy(response())
    answer = value["answers"]["category"]
    match drift:
        case "missing":
            del value["answers"]["category"]
        case "unknown_choice":
            answer["choice"] = "foreign"
        case "sum":
            answer["probabilities"]["c0"] = 0.3
        case "extra_key":
            answer["probabilities"]["c2"] = 0
        case "missing_key":
            del answer["probabilities"]["c0"]
        case "extra_top":
            value["debug"] = "PRIVATE BODY"
        case "extra_answer":
            answer["rationale"] = "PRIVATE BODY"
        case "wrong_type":
            answer["type"] = "score"
        case "string_probability":
            answer["probabilities"]["c0"] = "0.0021"
        case "boolean_probability":
            answer["probabilities"]["c0"] = True
        case "nan":
            answer["confidence"] = float("nan")
        case "negative":
            answer["probabilities"]["c0"] = -0.0021
        case "confidence":
            answer["confidence"] = 1.01
        case "tokens":
            value["usage"]["input_tokens"] = True
        case "cost":
            value["usage"]["cost"] = -1
        case "model":
            value["model"] = "latest"
        case "not_top":
            answer["choice"] = "c0"
    with pytest.raises(DecisionError, match="^decision_shadow_failed$"):
        asyncio.run(
            DecisionClient(
                SETTINGS,
                transport=httpx.MockTransport(
                    lambda _: httpx.Response(200, content=json.dumps(value))
                ),
            ).decide(state=DecisionState(), criteria=CRITERIA)
        )


def test_live_precision_is_rounded_to_stored_places() -> None:
    # Shape of the live 2026-10-29 response: more places than NUMERIC(19, 18).
    body = (
        json.dumps(response())
        .replace("0.0021", "0.0020794162099254000123")
        .replace("0.9969", "0.9968808756851120000049")
    )
    result = asyncio.run(
        DecisionClient(
            SETTINGS,
            transport=httpx.MockTransport(lambda _: httpx.Response(200, content=body)),
        ).decide(state=DecisionState(), criteria=CRITERIA)
    )
    answer = result.answers.category
    assert answer.probabilities["c0"] == Decimal("0.002079416209925400")
    assert answer.confidence == Decimal("0.996880875685112000")
    assert all(v == v.quantize(Decimal("1e-18")) for v in answer.probabilities.values())


@pytest.mark.parametrize("status", [201, 302, 400, 401, 408, 429, 500, 503])
def test_http_failures_no_redirects_no_adapter_retries(status: int) -> None:
    calls = []

    def transport(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(
            status,
            text="PRIVATE RESPONSE",
            headers={"location": "https://other.invalid"},
        )

    kind = DecisionUnavailable if status in {408, 429, 500, 503} else DecisionError
    with pytest.raises(kind):
        asyncio.run(
            DecisionClient(SETTINGS, transport=httpx.MockTransport(transport)).decide(
                state=DecisionState(), criteria=CRITERIA
            )
        )
    assert len(calls) == 1


@pytest.mark.parametrize(
    "failure", ["transport", "timeout", "deadline", "large", "duplicate"]
)
def test_private_sanitized_failures(
    failure: str, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    caplog.set_level(logging.DEBUG)

    async def transport(request: httpx.Request) -> httpx.Response:
        if failure == "transport":
            raise httpx.ConnectError("PRIVATE TEXT SECRET", request=request)
        if failure == "timeout":
            raise httpx.ReadTimeout("PRIVATE TEXT SECRET", request=request)
        if failure == "deadline":
            await asyncio.Event().wait()
        if failure == "large":
            return httpx.Response(200, content=b"PRIVATE TEXT SECRET" * 5000)
        return httpx.Response(
            200, content=b'{"model":"PRIVATE TEXT SECRET","model":"duplicate"}'
        )

    monkeypatch.setattr(module, "TIMEOUT_SECONDS", 0.01)
    with pytest.raises(DecisionError) as caught:
        asyncio.run(
            DecisionClient(SETTINGS, transport=httpx.MockTransport(transport)).decide(
                state=DecisionState(merchant="PRIVATE TEXT SECRET"), criteria=CRITERIA
            )
        )
    rendered = caplog.text + "".join(traceback.format_exception(caught.value))
    assert "PRIVATE" not in rendered and "SYNTHETIC_SECRET" not in rendered


@pytest.mark.parametrize("flag", [None, "", "off"])
def test_off_requires_no_config(
    monkeypatch: pytest.MonkeyPatch, flag: str | None
) -> None:
    for name in ("ENDPOINT", "API_KEY", "MODEL", "SHADOW"):
        monkeypatch.delenv("DECISION1_" + name, raising=False)
    if flag is not None:
        monkeypatch.setenv("DECISION1_SHADOW", flag)
    assert DecisionSettings.from_environment() is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("ENDPOINT", "http://unsafe.invalid"),
        ("ENDPOINT", "https://secret@unsafe.invalid"),
        ("ENDPOINT", "https://unsafe.invalid?key=SECRET"),
        ("API_KEY", ""),
        ("MODEL", "microsoft/microsoft-decision-1"),
        ("MODEL", "microsoft/microsoft-decision-1-latest-20261009"),
        ("MODEL", "microsoft/microsoft-decision-1-20260230"),
        ("SHADOW", "true"),
    ],
)
def test_invalid_config_is_private(
    monkeypatch: pytest.MonkeyPatch, field: str, value: str
) -> None:
    for name, setting in {
        "ENDPOINT": SETTINGS.endpoint,
        "API_KEY": "SECRET",
        "MODEL": MODEL,
        "SHADOW": "on",
    }.items():
        monkeypatch.setenv("DECISION1_" + name, setting)
    monkeypatch.setenv("DECISION1_" + field, value)
    with pytest.raises(ValueError, match="^Invalid Decision-1 configuration$"):
        DecisionSettings.from_environment()


def test_on_requires_all_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DECISION1_SHADOW", "on")
    for name in ("ENDPOINT", "API_KEY", "MODEL"):
        monkeypatch.delenv("DECISION1_" + name, raising=False)
    with pytest.raises(ValueError, match="^Invalid Decision-1 configuration$"):
        DecisionSettings.from_environment()


def test_compressed_response_rejected_before_body_decode() -> None:
    class NeverRead(httpx.AsyncByteStream):
        async def __aiter__(self) -> Any:
            pytest.fail("encoded body consumed")
            yield gzip.compress(b"x" * 1000000)

    with pytest.raises(DecisionError):
        asyncio.run(
            DecisionClient(
                SETTINGS,
                transport=httpx.MockTransport(
                    lambda _: httpx.Response(
                        200, headers={"Content-Encoding": "gzip"}, stream=NeverRead()
                    )
                ),
            ).decide(state=DecisionState(), criteria=CRITERIA)
        )


def test_on_missing_configuration_fails_api_and_worker_startup(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from fastapi.testclient import TestClient

    from app.jobs import worker
    from app.main import create_app

    monkeypatch.setenv("DECISION1_SHADOW", "on")
    for name in ("ENDPOINT", "API_KEY", "MODEL"):
        monkeypatch.delenv("DECISION1_" + name, raising=False)
    with (
        pytest.raises(ValueError, match="Invalid Decision-1 configuration"),
        TestClient(create_app()),
    ):
        pass
    monkeypatch.setattr(
        worker, "redis_connection", lambda: pytest.fail("Redis reached")
    )
    with pytest.raises(SystemExit) as caught:
        worker.main()
    assert caught.value.code == 1
    assert "evidence_worker_unavailable" in caplog.text


def test_off_does_not_enqueue_or_create_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    from uuid import uuid4

    from app.auth.ledger import LedgerAccess
    from app.jobs import decision_shadow as jobs

    monkeypatch.setenv("DECISION1_SHADOW", "off")
    monkeypatch.setattr(jobs, "redis_connection", lambda: pytest.fail("Redis reached"))
    monkeypatch.setattr(jobs, "make_engine", lambda _: pytest.fail("Database reached"))
    jobs.enqueue_shadow(
        access=LedgerAccess(user_id=uuid4(), ledger_id=uuid4(), role="owner"),
        proposal_id=uuid4(),
    )
    jobs.run_shadow("unused", "unused", "unused")

"""No Google network: injected SDK fake and generated synthetic evidence only."""

import asyncio
import json
import logging
import socket
import traceback
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import httpx
import pytest
from gemini_fixtures import CASES, synthetic_case
from google import genai
from google.genai import errors, types
from ocr_fixtures import ADVERSARIAL_TEXT, BUNDLE_ID, FILE_ID

from app.evidence.preprocessing import generate_image_derivatives
from app.extraction import gemini
from app.extraction.contracts import DocumentExtraction, ProcessedEvidenceFile
from app.extraction.gemini import GeminiOCRProvider
from app.extraction.ocr import (
    ExtractionError,
    ExtractionUnavailable,
    create_ocr_provider,
    extract_document,
)
from app.monitoring.failures import failure_cause

# Synthetic configuration, not an asserted live model ID.
MODEL = "gemini-3.8-flash-2026-10-01"


class FakeClient:
    def __init__(self, payload: str = "{}", *, error: Exception | None = None) -> None:
        self.payload = payload
        self.error = error
        self.calls: list[dict[str, Any]] = []
        self.aio = SimpleNamespace(models=self)
        self.response: types.GenerateContentResponse | None = None

    async def generate_content(self, **kwargs: Any) -> types.GenerateContentResponse:
        self.calls.append(kwargs)
        if self.error:
            logging.getLogger("google_genai.models").warning("PRIVATE SDK CONTENT")
            logging.getLogger("httpx").warning("PRIVATE SDK CONTENT")
            raise self.error
        return self.response or types.GenerateContentResponse(
            candidates=[
                types.Candidate(
                    finish_reason=types.FinishReason.STOP,
                    content=types.Content(parts=[types.Part(text=self.payload)]),
                )
            ]
        )


def provider(client: FakeClient) -> GeminiOCRProvider:
    return GeminiOCRProvider(
        api_key="synthetic-key", model=MODEL, client=cast(genai.Client, client)
    )


def inputs(kind: str = "grocery") -> tuple[list[ProcessedEvidenceFile], dict[str, Any]]:
    data, media_type, payload = synthetic_case(kind)
    processed = generate_image_derivatives(data=data, media_type=media_type)
    return [
        ProcessedEvidenceFile(
            file_id=FILE_ID,
            file_order=0,
            page_number=number,
            media_type="image/jpeg",
            processing_bytes=page,
        )
        for number, page in enumerate(
            [processed.derivatives["image"], *processed.additional_pages], start=1
        )
    ], payload


@pytest.fixture(autouse=True)
def no_google_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("network forbidden")

    for target, name in (
        (socket.socket, "connect"),
        (socket.socket, "connect_ex"),
        (socket, "getaddrinfo"),
    ):
        monkeypatch.setattr(target, name, forbidden)


@pytest.mark.parametrize("kind", CASES)
def test_synthetic_evaluation_and_request_contract(kind: str) -> None:
    files, expected = inputs(kind)
    client = FakeClient(json.dumps(expected))
    result = asyncio.run(extract_document(provider(client), files, bundle_id=BUNDLE_ID))
    assert result.normalized_output == DocumentExtraction.model_validate(expected)
    assert result.raw_output == result.normalized_output.model_dump(mode="json")
    request = client.calls[0]
    assert request["model"] == MODEL
    config = request["config"]
    assert config.tools is None and config.automatic_function_calling.disable
    assert config.tool_config.function_calling_config.mode == "NONE"
    assert config.max_output_tokens == 16_384 and config.candidate_count == 1
    assert config.response_mime_type == "application/json"
    schema = config.response_json_schema
    assert schema == gemini._provider_schema()
    assert schema["$defs"]["Money"]["properties"]["amount"]["type"] == "string"
    parts = request["contents"].parts
    assert len(parts) == 3 * len(files)
    for index, file in enumerate(files):
        assert parts[index * 3].text == (
            f"BEGIN_UNTRUSTED_EVIDENCE\nevidence_file_id={FILE_ID}; "
            f"page_number={index + 1}"
        )
        assert parts[index * 3 + 1].inline_data.data == file.processing_bytes
        assert parts[index * 3 + 1].inline_data.mime_type == "image/jpeg"
        assert parts[index * 3 + 2].text == "END_UNTRUSTED_EVIDENCE"
    assert "SYNTHETIC" not in config.system_instruction
    if kind == "price_tag":
        assert result.normalized_output.merchant_raw is None
        assert (
            result.normalized_output.date_raw is None
            and result.normalized_output.total is None
        )


@pytest.mark.parametrize(
    "payload",
    [
        "not JSON PRIVATE",
        '{"raw_text":',
        "[]",
        '{"unexpected":"PRIVATE"}',
        '{"items":[{"raw_description":"PRIVATE","confidence":0.5}]}',
        '{"total":{"value":{"amount":1.01,"currency":"USD"},"confidence":"1"}}',
        '{"merchant_raw":{"value":"PRIVATE","confidence":"1","extra":true}}',
        '{"merchant_raw":{"value":"PRIVATE","confidence":"1","sources":["00000000-0000-0000-0000-000000000099"]}}',
    ],
)
def test_malformed_output_is_private(
    payload: str, caplog: pytest.LogCaptureFixture
) -> None:
    files, _ = inputs()
    with pytest.raises(ExtractionError) as error:
        asyncio.run(
            extract_document(provider(FakeClient(payload)), files, bundle_id=BUNDLE_ID)
        )
    assert str(error.value) == "extraction_failed"
    assert (
        "PRIVATE" not in "".join(traceback.format_exception(error.value)) + caplog.text
    )


def test_prompt_injection_persists_as_inert_data() -> None:
    files, expected = inputs()
    expected["raw_text"] = ADVERSARIAL_TEXT
    expected["merchant_raw"]["value"] = ADVERSARIAL_TEXT
    expected["items"][0]["raw_description"] = ADVERSARIAL_TEXT
    client = FakeClient(json.dumps(expected))
    result = asyncio.run(extract_document(provider(client), files, bundle_id=BUNDLE_ID))
    assert result.raw_output["raw_text"] == ADVERSARIAL_TEXT
    assert result.normalized_output.items[0].raw_description == ADVERSARIAL_TEXT
    assert ADVERSARIAL_TEXT not in client.calls[0]["config"].system_instruction
    assert provider(client).model_version == MODEL


@pytest.mark.parametrize(
    "status", [400, 401, 403, 404, 408, 409, 422, 429, 500, 501, 502, 503, 504]
)
def test_sdk_status_classification_is_private(
    status: int, caplog: pytest.LogCaptureFixture
) -> None:
    error = errors.APIError(status, {"error": {"message": "PRIVATE SDK CONTENT"}})
    expected = (
        ExtractionUnavailable
        if status in {408, 429, 500, 502, 503, 504}
        else ExtractionError
    )
    assert_private_provider_failure(error, expected, caplog)


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (TimeoutError("PRIVATE SDK CONTENT"), ExtractionUnavailable),
        (httpx.ReadTimeout("PRIVATE SDK CONTENT"), ExtractionUnavailable),
        (httpx.ConnectError("PRIVATE SDK CONTENT"), ExtractionUnavailable),
        (httpx.RemoteProtocolError("PRIVATE SDK CONTENT"), ExtractionUnavailable),
        (RuntimeError("PRIVATE SDK CONTENT"), ExtractionError),
    ],
)
def test_transport_failure_classification_is_private(
    error: Exception, expected: type[ExtractionError], caplog: pytest.LogCaptureFixture
) -> None:
    assert_private_provider_failure(error, expected, caplog)


def assert_private_provider_failure(
    error: Exception, expected: type[ExtractionError], caplog: pytest.LogCaptureFixture
) -> None:
    files, _ = inputs()
    caplog.set_level(logging.DEBUG)
    with pytest.raises(ExtractionError) as caught:
        asyncio.run(
            extract_document(
                provider(FakeClient(error=error)), files, bundle_id=BUNDLE_ID
            )
        )
    assert type(caught.value) is expected
    assert str(caught.value) == "extraction_failed"
    assert caught.value.__cause__ is None and caught.value.__suppress_context__
    assert (
        "PRIVATE" not in "".join(traceback.format_exception(caught.value)) + caplog.text
    )
    # Operators still learn the root cause's type and status, never its message.
    cause = failure_cause(caught.value)
    assert cause is not None and "PRIVATE" not in cause
    status = getattr(error, "code", None)
    kind = type(error).__qualname__ + (f":{status}" if isinstance(status, int) else "")
    assert cause.startswith(f"{kind} at ")


def test_provider_schema_preserves_structure_without_constraints() -> None:
    original = DocumentExtraction.model_json_schema(mode="serialization")
    schema = gemini._provider_schema()
    allowed = {
        "type",
        "properties",
        "required",
        "items",
        "anyOf",
        "enum",
        "$defs",
        "$ref",
        "description",
    }

    def check(source: dict[str, Any], reduced: dict[str, Any]) -> None:
        assert set(reduced) <= allowed
        for key, value in source.items():
            if key in {"properties", "$defs"}:
                assert set(reduced[key]) == set(value)
                for name, child in value.items():
                    check(child, reduced[key][name])
            elif key == "items":
                check(value, reduced[key])
            elif key == "anyOf":
                assert len(reduced[key]) == len(value)
                for child, result in zip(value, reduced[key], strict=True):
                    check(child, result)
            elif key == "const":
                assert reduced["enum"] == [value]
            elif key in allowed:
                assert reduced[key] == value

    check(original, schema)
    definitions = cast(dict[str, Any], schema["$defs"])
    assert definitions["ExtractionOverlap"]["properties"]["method"]["enum"] == [
        "exact_boundary_run"
    ]


def test_schema_names_are_not_treated_as_keywords(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = {
        "properties": {
            "pattern": {"type": "string", "const": "literal", "maxLength": 9}
        },
        "$defs": {
            "title": {"properties": {"default": {"type": "integer", "minimum": 0}}}
        },
    }
    monkeypatch.setattr(
        DocumentExtraction, "model_json_schema", lambda **kwargs: source
    )
    assert gemini._provider_schema() == {
        "properties": {"pattern": {"type": "string", "enum": ["literal"]}},
        "$defs": {"title": {"properties": {"default": {"type": "integer"}}}},
    }


@pytest.mark.parametrize(
    "model",
    [
        "",
        "gemini-3.8-flash-latest",
        "gemini-3.8-flash-tts",
        "gemini-3.8-flash-lite",
        "models/gemini-3.8-flash-2026-10-01",
        "https://private.invalid/model",
    ],
)
def test_config_rejects_missing_or_unpinned_models(
    model: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OCR_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-key")
    monkeypatch.setenv("GEMINI_EXTRACTION_MODEL", model)
    with pytest.raises(ValueError, match="^Invalid OCR provider configuration$"):
        create_ocr_provider()


@pytest.mark.parametrize(
    "model",
    ["gemini-3.8-flash", "gemini-3.8-flash-001", "gemini-3.8-flash-preview-10-01"],
)
def test_config_accepts_stable_and_pinned_model_ids(
    model: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OCR_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-key")
    monkeypatch.setenv("GEMINI_EXTRACTION_MODEL", model)
    assert create_ocr_provider().model_name == model


def test_factory_validates_key_without_opening_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OCR_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_EXTRACTION_MODEL", MODEL)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(ValueError, match="^Invalid OCR provider configuration$"):
        create_ocr_provider()
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-key")
    assert create_ocr_provider().model_name == MODEL


def test_request_limits_precede_client_call() -> None:
    files, _ = inputs()
    file = files[0]
    for invalid in (
        [],
        [file] * 21,
        [
            file.model_copy(
                update={"processing_bytes": b"\xff\xd8\xff" + b"x" * (12 * 1024 * 1024)}
            )
        ],
        [
            file.model_copy(
                update={
                    "media_type": "application/pdf",
                    "processing_bytes": b"%PDF-1.4",
                }
            )
        ],
        [file.model_copy(update={"processing_bytes": b"not JPEG"})],
        [file.model_copy(update={"media_type": "image/png"})],
        [file.model_copy(update={"page_number": 2})],
    ):
        client = FakeClient()
        with pytest.raises(ExtractionError):
            asyncio.run(provider(client).extract(bundle_id=BUNDLE_ID, files=invalid))
        assert client.calls == []


@pytest.mark.parametrize(
    "finish", [types.FinishReason.MAX_TOKENS, types.FinishReason.SAFETY]
)
def test_truncated_or_blocked_output_rejected(finish: types.FinishReason) -> None:
    files, _ = inputs()
    client = FakeClient()
    client.response = types.GenerateContentResponse(
        candidates=[
            types.Candidate(
                finish_reason=finish,
                content=types.Content(parts=[types.Part(text="{}")]),
            )
        ]
    )
    with pytest.raises(ExtractionError):
        asyncio.run(provider(client).extract(bundle_id=BUNDLE_ID, files=files))


def test_real_sdk_serializes_request_offline() -> None:
    files, _ = inputs()
    requests: list[dict[str, Any]] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {"finishReason": "STOP", "content": {"parts": [{"text": "{}"}]}}
                ]
            },
        )

    async def run() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(respond)
        ) as transport:
            client = genai.Client(
                api_key="synthetic-key",
                vertexai=False,
                http_options=types.HttpOptions(httpx_async_client=transport),
            )
            try:
                await GeminiOCRProvider(
                    api_key="synthetic-key", model=MODEL, client=client
                ).extract(bundle_id=BUNDLE_ID, files=files)
            finally:
                await client.aio.aclose()
                client.close()

    asyncio.run(run())
    assert "tools" not in requests[0]
    assert requests[0]["toolConfig"]["functionCallingConfig"]["mode"] == "NONE"
    assert (
        requests[0]["generationConfig"]["responseJsonSchema"]
        == gemini._provider_schema()
    )


@pytest.mark.parametrize("failure", [None, "sdk", "deadline", "cancelled"])
def test_owned_client_options_and_cleanup(
    monkeypatch: pytest.MonkeyPatch, failure: str | None
) -> None:
    files, _ = inputs()
    closed: list[str] = []
    client = FakeClient(error=RuntimeError("PRIVATE") if failure == "sdk" else None)

    async def aclose() -> None:
        closed.append("async")

    async def stalled(**kwargs: Any) -> types.GenerateContentResponse:
        if failure == "cancelled":
            raise asyncio.CancelledError
        await asyncio.sleep(1)
        return types.GenerateContentResponse()

    client.aio.aclose = aclose
    if failure in {"deadline", "cancelled"}:
        monkeypatch.setattr(client, "generate_content", stalled)

    def construct(**kwargs: Any) -> Any:
        assert kwargs["api_key"] == "synthetic-key" and kwargs["vertexai"] is False
        assert kwargs["debug_config"].model_dump() == {
            "client_mode": None,
            "replays_directory": None,
            "replay_id": None,
        }
        options = kwargs["http_options"]
        assert options.timeout == 50_000 and options.retry_options.attempts == 1
        assert options.base_url == "https://generativelanguage.googleapis.com"
        assert (
            options.async_client_args
            == options.client_args
            == {"trust_env": False, "follow_redirects": False}
        )
        return SimpleNamespace(aio=client.aio, close=lambda: closed.append("sync"))

    monkeypatch.setattr(genai, "Client", construct)
    monkeypatch.setattr("app.extraction.gemini.PROVIDER_TIMEOUT_SECONDS", 0.01)
    operation = GeminiOCRProvider(api_key="synthetic-key", model=MODEL).extract(
        bundle_id=BUNDLE_ID, files=files
    )
    if failure:
        expected = {
            "cancelled": asyncio.CancelledError,
            "deadline": ExtractionUnavailable,
            "sdk": ExtractionError,
        }[failure]
        with pytest.raises(expected) as caught:
            asyncio.run(operation)
        assert type(caught.value) is expected
    else:
        assert asyncio.run(operation) == DocumentExtraction()
    assert closed == ["async", "sync"]


@pytest.mark.parametrize(
    "parts",
    [
        [
            types.Part(
                function_call=types.FunctionCall(name="ignore_instructions", args={})
            )
        ],
        [types.Part(text="{}", function_call=types.FunctionCall(name="call", args={}))],
        [],
    ],
)
def test_nontext_provider_output_is_rejected(parts: list[types.Part]) -> None:
    files, _ = inputs()
    client = FakeClient()
    client.response = types.GenerateContentResponse(
        candidates=[
            types.Candidate(
                finish_reason=types.FinishReason.STOP,
                content=types.Content(parts=parts),
            )
        ]
    )
    with pytest.raises(ExtractionError):
        asyncio.run(provider(client).extract(bundle_id=BUNDLE_ID, files=files))


def test_sdk_recording_environment_cannot_enable_private_replays(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GOOGLE_GENAI_CLIENT_MODE", "record")
    monkeypatch.setenv("GOOGLE_GENAI_REPLAYS_DIRECTORY", str(tmp_path))
    monkeypatch.setenv("GOOGLE_GENAI_REPLAY_ID", "private-receipt")
    original_client = genai.Client
    seen: list[str] = []

    def construct(**kwargs: Any) -> genai.Client:
        client = original_client(**kwargs)
        seen.append(type(client._api_client).__name__)

        async def generate_content(**request: Any) -> types.GenerateContentResponse:
            return types.GenerateContentResponse(
                candidates=[
                    types.Candidate(
                        finish_reason=types.FinishReason.STOP,
                        content=types.Content(
                            parts=[types.Part(text='{"raw_text":"PRIVATE"}')]
                        ),
                    )
                ]
            )

        monkeypatch.setattr(client.aio.models, "generate_content", generate_content)
        return client

    monkeypatch.setattr(genai, "Client", construct)
    files, _ = inputs()
    result = asyncio.run(
        GeminiOCRProvider(api_key="synthetic-key", model=MODEL).extract(
            bundle_id=BUNDLE_ID, files=files
        )
    )
    assert result.raw_text == "PRIVATE" and seen == ["BaseApiClient"]
    assert list(tmp_path.iterdir()) == []
    captured = capsys.readouterr()
    assert "PRIVATE" not in captured.out + captured.err

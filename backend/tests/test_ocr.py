import asyncio
import json
import socket
import traceback
from decimal import Decimal
from typing import Any, cast
from uuid import UUID

import httpx
import pytest
from fastapi.testclient import TestClient
from ocr_fixtures import ADVERSARIAL_TEXT, BUNDLE_ID, FILE_ID, synthetic_fixture
from pydantic import ValidationError

from app.auth.settings import AuthSettings
from app.extraction.contracts import (
    ConfidenceField,
    DocumentExtraction,
    ExtractedItem,
    ExtractedItemSource,
    Money,
    OCRProvider,
    ProcessedEvidenceFile,
)
from app.extraction.ocr import (
    ExtractionError,
    MockOCRProvider,
    create_ocr_provider,
    extract_document,
)
from app.main import create_app


class ResultProvider(MockOCRProvider):
    def __init__(self, result: Any) -> None:
        self.result = result

    async def extract(
        self, *, bundle_id: UUID, files: list[ProcessedEvidenceFile]
    ) -> DocumentExtraction:
        assert bundle_id == BUNDLE_ID
        return cast(DocumentExtraction, self.result)


def run(
    provider: OCRProvider, files: list[ProcessedEvidenceFile]
) -> DocumentExtraction:
    return asyncio.run(
        extract_document(provider, files, bundle_id=BUNDLE_ID)
    ).normalized_output


@pytest.mark.parametrize(
    "amount",
    [
        54.7525,
        54,
        True,
        float("nan"),
        float("inf"),
        "NaN",
        "Infinity",
        "-Infinity",
        "-0.01",
    ],
)
def test_money_rejects_unsafe_json_numbers(amount: object) -> None:
    with pytest.raises(ValidationError):
        Money.model_validate_json(json.dumps({"amount": amount, "currency": "USD"}))


def test_decimal_precision_and_unknowns_are_preserved() -> None:
    value = Money.model_validate_json('{"amount":"54.7525","currency":"USD"}')
    assert value.amount == Decimal("54.7525")
    assert json.loads(value.model_dump_json())["amount"] == "54.7525"
    assert DocumentExtraction().model_dump() == {
        "merchant_raw": None,
        "date_raw": None,
        "total": None,
        "subtotal": None,
        "tax": None,
        "tip": None,
        "payment_raw": None,
        "items": [],
        "overlaps": [],
        "raw_text": None,
    }
    assert (
        ExtractedItem(raw_description="unknown", confidence=Decimal("0")).quantity
        is None
    )


@pytest.mark.parametrize("confidence", ["-0.0001", "1.0001", "NaN", "Infinity", 0.5])
def test_confidence_bounds(confidence: object) -> None:
    for model, field in (
        (ConfidenceField[str], "value"),
        (ExtractedItem, "raw_description"),
    ):
        with pytest.raises(ValidationError):
            model.model_validate({field: "synthetic", "confidence": confidence})


@pytest.mark.parametrize("confidence", ["0", "1"])
def test_confidence_endpoints(confidence: str) -> None:
    assert ConfidenceField[str].model_validate(
        {"value": "synthetic", "confidence": confidence}
    ).confidence == Decimal(confidence)


@pytest.mark.parametrize(
    "payload",
    [
        {"raw_text": "x" * 100_001},
        {"merchant_raw": {"value": "x" * 513, "confidence": "1"}},
        {"date_raw": {"value": 20261018, "confidence": "1"}},
        {"items": [{"raw_description": "x" * 1025, "confidence": "1"}]},
        {"items": [{"raw_description": "x", "confidence": "1"}] * 501},
        {"items": [{"raw_description": "x", "confidence": "1", "quantity": 1.1}]},
        {
            "total": {
                "value": {"amount": "1" * 65, "currency": "USD"},
                "confidence": "1",
            }
        },
        {"total": {"value": {"amount": "1", "currency": "USDX"}, "confidence": "1"}},
        {"merchant_raw": {"value": "x", "confidence": "1", "sources": ["x" * 37]}},
        {
            "merchant_raw": {
                "value": "x",
                "confidence": "1",
                "sources": [str(FILE_ID)] * 21,
            }
        },
        {"unexpected": "private provider data"},
        {"merchant_raw": {"value": "x", "confidence": "1", "unexpected": True}},
        {
            "total": {
                "value": {"amount": "1", "currency": "USD", "unexpected": True},
                "confidence": "1",
            }
        },
        {"items": [{"raw_description": "x", "confidence": "1", "unexpected": True}]},
    ],
)
def test_result_limits_and_extra_fields(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        DocumentExtraction.model_validate(payload)
    file, _, _ = synthetic_fixture()
    with pytest.raises(ExtractionError, match="^extraction_failed$"):
        run(ResultProvider(payload), [file])


@pytest.mark.parametrize("text", ["SYNTHETIC MART", ADVERSARIAL_TEXT])
def test_mock_fixture_is_deterministic_inert_and_offline(
    text: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    file, expected, provider = synthetic_fixture(text)
    calls: list[str] = []

    def forbidden(*args: Any, **kwargs: Any) -> Any:
        calls.append("network")
        raise AssertionError("network forbidden")

    for target, name in (
        (socket.socket, "connect"),
        (socket.socket, "connect_ex"),
        (socket, "create_connection"),
        (socket, "getaddrinfo"),
        (httpx.Client, "send"),
        (httpx.AsyncClient, "send"),
    ):
        monkeypatch.setattr(target, name, forbidden)
    actual = run(provider, [file])
    assert actual == expected == run(provider, [file])
    assert actual is not expected
    assert actual.raw_text == text
    assert actual.total and actual.total.value.amount == Decimal("54.7525")
    unknown, _, _ = synthetic_fixture("SYNTHETIC UNKNOWN")
    assert run(provider, [unknown]) == DocumentExtraction()
    assert run(MockOCRProvider(), [file]).raw_text is None
    assert calls == []


@pytest.mark.parametrize(
    "field",
    [
        "merchant_raw",
        "date_raw",
        "total",
        "subtotal",
        "tax",
        "tip",
        "payment_raw",
        "items",
    ],
)
def test_stage_rejects_foreign_sources(field: str) -> None:
    file, _, _ = synthetic_fixture()
    value: dict[str, object] = {"confidence": "1", "sources": [str(UUID(int=99))]}
    payload: dict[str, object]
    if field == "items":
        value["raw_description"] = "synthetic"
        value["sources"] = [
            {"evidence_file_id": str(UUID(int=99)), "line_index": 0, "confidence": "1"}
        ]
        payload = {field: [value]}
    else:
        value["value"] = (
            {"amount": "1", "currency": "USD"}
            if field in {"total", "subtotal", "tax", "tip"}
            else "synthetic"
        )
        payload = {field: value}
    with pytest.raises(ExtractionError):
        run(ResultProvider(DocumentExtraction.model_validate(payload)), [file])


def test_stage_revalidates_constructed_and_mutated_models_including_mock() -> None:
    file, result, provider = synthetic_fixture()
    result.items[0].sources.append(
        ExtractedItemSource(
            evidence_file_id=str(UUID(int=99)), line_index=0, confidence=Decimal("1")
        )
    )
    with pytest.raises(ExtractionError):
        run(provider, [file])
    for invalid in (
        DocumentExtraction.model_construct(raw_text=42),
        DocumentExtraction.model_construct(
            total=ConfidenceField[Money].model_construct(
                value=Money.model_construct(amount=1.5, currency="USD"),
                confidence=Decimal("1"),
                sources=[],
            )
        ),
        DocumentExtraction().model_copy(update={"unexpected": "secret"}),
    ):
        with pytest.raises(ExtractionError):
            run(ResultProvider(invalid), [file])


@pytest.mark.parametrize(
    "amount",
    [
        Decimal("NaN"),
        Decimal("Infinity"),
        Decimal("1e100000"),
        Decimal("1e-100000"),
        Decimal("1" * 65),
        "1e100000",
    ],
)
def test_decimal_objects_and_exponents_are_bounded(amount: object) -> None:
    with pytest.raises(ValidationError):
        Money.model_validate({"amount": amount, "currency": "USD"})


def test_stage_orders_files_and_snapshots_provenance() -> None:
    file, _, _ = synthetic_fixture()
    other = file.model_copy(update={"file_id": UUID(int=99), "file_order": 1})

    class OrderedProvider(MockOCRProvider):
        async def extract(
            self, *, bundle_id: UUID, files: list[ProcessedEvidenceFile]
        ) -> DocumentExtraction:
            assert files == [file, other]
            files.clear()
            return DocumentExtraction.model_validate(
                {
                    "merchant_raw": {
                        "value": "SYNTHETIC MART",
                        "confidence": "1",
                        "sources": [str(file.file_id), str(other.file_id)],
                    }
                }
            )

    original = [other, file]
    assert run(OrderedProvider(), original).merchant_raw is not None
    assert original == [other, file]
    assert run(MockOCRProvider(), []) == DocumentExtraction()


def test_stage_rejects_invalid_files_before_provider_call() -> None:
    file, _, _ = synthetic_fixture()
    large = b"x" * (20 * 1024 * 1024)
    oversized_bundle = [
        file.model_copy(
            update={
                "file_id": UUID(int=index),
                "file_order": index,
                "processing_bytes": large,
            }
        )
        for index in range(6)
    ]
    calls: list[bool] = []

    class UnreachableProvider(MockOCRProvider):
        async def extract(self, **kwargs: Any) -> DocumentExtraction:
            calls.append(True)
            return DocumentExtraction()

    for files in (
        [file, file],
        [file, file.model_copy(update={"file_id": UUID(int=99)})],
        [file.model_copy(update={"media_type": "text/html"})],
        [file.model_copy(update={"file_order": -1})],
        [file.model_copy(update={"processing_bytes": b""})],
        [file.model_copy(update={"processing_bytes": large + b"x"})],
        [file.model_copy(update={"ledger_id": UUID(int=99)})],
        [file] * 21,
        oversized_bundle,
    ):
        with pytest.raises(ExtractionError):
            run(UnreachableProvider(), files)
    assert calls == []


def test_cancellation_is_not_converted_to_extraction_failure() -> None:
    class CancelledProvider(MockOCRProvider):
        async def extract(self, **kwargs: Any) -> DocumentExtraction:
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        run(CancelledProvider(), [])


def test_private_model_representations() -> None:
    file, result, _ = synthetic_fixture()
    assert "SYNTHETIC MART" not in str(result) + repr(result)
    assert "PNG" not in str(file) + repr(file)


@pytest.mark.parametrize("amount", [Decimal("0.0000001"), Decimal("1E+2")])
def test_raw_snapshot_preserves_typed_decimal_serialization(amount: Decimal) -> None:
    expected = DocumentExtraction(
        total=ConfidenceField[Money](
            value=Money(amount=amount, currency="USD"),
            confidence=Decimal("1E-7"),
        )
    )
    result = asyncio.run(
        extract_document(ResultProvider(expected), [], bundle_id=BUNDLE_ID)
    )
    assert result.raw_output == expected.model_dump(mode="json")
    assert result.normalized_output.total is not None
    assert result.normalized_output.total.value.amount == amount
    assert result.normalized_output.total.confidence == Decimal("1E-7")


def test_provider_transport_fields_cannot_enter_raw_snapshot() -> None:
    class TransportResult(DocumentExtraction):
        storage_key: str

    with pytest.raises(ExtractionError):
        run(ResultProvider(TransportResult(storage_key="PRIVATE TRANSPORT KEY")), [])


def test_provider_failures_are_private(caplog: pytest.LogCaptureFixture) -> None:
    class FailingProvider(MockOCRProvider):
        async def extract(self, **kwargs: Any) -> DocumentExtraction:
            raise RuntimeError("PRIVATE PROVIDER TEXT")

    file, _, _ = synthetic_fixture()
    for provider in (
        FailingProvider(),
        ResultProvider({"private": "PRIVATE PROVIDER TEXT"}),
    ):
        with pytest.raises(ExtractionError) as error:
            run(provider, [file])
        assert str(error.value) == "extraction_failed"
        assert "PRIVATE PROVIDER TEXT" not in "".join(
            traceback.format_exception(error.value)
        )
    assert "PRIVATE PROVIDER TEXT" not in caplog.text


def test_factory_default_and_startup_fail_fast(
    monkeypatch: pytest.MonkeyPatch,
    auth_settings: AuthSettings,
) -> None:
    monkeypatch.delenv("OCR_PROVIDER", raising=False)
    assert isinstance(create_ocr_provider(), MockOCRProvider)
    application = create_app(auth_settings=auth_settings)
    with TestClient(application):
        assert isinstance(application.state.ocr_provider, MockOCRProvider)
    monkeypatch.setenv("OCR_PROVIDER", "private-invalid-value")
    with pytest.raises(ValueError, match="^Invalid OCR provider configuration$"):
        with TestClient(create_app()):
            pytest.fail("Startup must reject unknown providers")

import asyncio
import json
from decimal import Decimal, localcontext
from typing import Any
from uuid import UUID

import pytest
from ocr_fixtures import (
    ADVERSARIAL_TEXT,
    BUNDLE_ID,
    FILE_ID,
    overlap_fixture,
    synthetic_pages,
)
from pydantic import ValidationError
from test_ocr import ResultProvider

from app.extraction import ocr
from app.extraction.contracts import (
    DocumentExtraction,
    ExtractedItemSource,
    ExtractionOverlap,
)
from app.extraction.ocr import ExtractionError, extract_document
from app.extraction.overlap import resolve_overlaps


def resolve(document: DocumentExtraction, file_count: int) -> DocumentExtraction:
    ids = [str(UUID(int=index + 1)) for index in range(file_count)]
    return DocumentExtraction.model_validate(
        resolve_overlaps(document, ordered_file_ids=ids), context={"file_ids": set(ids)}
    )


def test_three_screenshots_resolve_without_double_counting() -> None:
    files, original, provider = overlap_fixture()
    snapshot = original.model_dump(mode="json")
    result = asyncio.run(extract_document(provider, files[::-1], bundle_id=BUNDLE_ID))
    actual = result.normalized_output
    assert len(original.items) == 8 and len(actual.items) == 6
    assert actual.subtotal is not None
    assert (
        sum(item.total_amount for item in actual.items if item.total_amount)
        == (actual.subtotal.value.amount)
        == Decimal("82.5125")
    )
    merged = [item for item in actual.items if len(item.sources) > 1]
    assert [item.raw_description for item in merged] == ["Toothpaste", "Soap"]
    for item in merged:
        assert len(item.sources) == len({s.evidence_file_id for s in item.sources}) == 2
        assert item.confidence == Decimal("0.9")
    assert [overlap.status for overlap in actual.overlaps] == ["merged", "merged"]
    assert [overlap.earlier_line_indexes for overlap in actual.overlaps] == [[2], [2]]
    assert [overlap.later_line_indexes for overlap in actual.overlaps] == [[0], [0]]
    assert result.raw_output == snapshot == original.model_dump(mode="json")
    assert sorted(
        (s.evidence_file_id, s.line_index, s.raw_text, s.confidence)
        for item in actual.items
        for s in item.sources
    ) == sorted(
        (s.evidence_file_id, s.line_index, s.raw_text, s.confidence)
        for item in original.items
        for s in item.sources
    )
    assert actual.items[-1].total_amount == Decimal("54.7525")
    assert actual.model_dump(mode="json")["items"][-1]["total_amount"] == "54.7525"


def test_longest_boundary_run_uses_line_order_and_decimal_equality() -> None:
    _, original, _ = synthetic_pages(
        [
            [("A", "1"), ("Tooth paste", "6.9900"), ("Soap", "2")],
            [(" TOOTH\tPASTE ", "6.99"), ("SOAP", "2.0"), ("B", "3")],
        ]
    )
    original.items.reverse()
    actual = resolve(original, 2)
    assert [i.raw_description for i in actual.items] == [
        "A",
        "Tooth paste",
        "Soap",
        "B",
    ]
    assert actual.overlaps[0].earlier_line_indexes == [1, 2]
    assert actual.overlaps[0].later_line_indexes == [0, 1]
    assert actual.items[1].total_amount == Decimal("6.9900")


@pytest.mark.parametrize(
    "pages,possible",
    [
        ([[("A", "1"), ("A", "1"), ("B", "2")]], False),
        ([[("A", "1"), ("X", "2")], [("B", "3"), ("X", "2"), ("C", "4")]], True),
        ([[("A", "1"), ("X", "2")], [("X", "2")]], True),
        ([[("X", "2")], [("X", "2"), ("A", "1")]], True),
        ([[("A", "1"), ("X", "2"), ("X", "2")], [("X", "2"), ("B", "3")]], True),
        ([[("A", "1"), ("X", None)], [("X", None), ("B", "2")]], False),
        ([[("A", "1"), ("X", "2")], [], [("X", "2"), ("B", "3")]], False),
        ([[("A", "1"), ("X", "2")], [("X", "2.0001"), ("B", "3")]], False),
    ],
)
def test_repeated_or_ambiguous_items_are_not_dropped(
    pages: list[list[tuple[str, str | None]]], possible: bool
) -> None:
    _, original, _ = synthetic_pages(pages)
    actual = resolve(original, len(pages))
    assert actual.items == original.items
    assert bool(actual.overlaps) is possible
    assert all(overlap.status == "possible" for overlap in actual.overlaps)


@pytest.mark.parametrize("field", ["quantity", "unit_price"])
@pytest.mark.parametrize("later", [None, "2", "3"])
def test_optional_decimal_fields_must_agree_when_both_known(
    field: str, later: str | None
) -> None:
    _, original, _ = synthetic_pages(
        [[("A", "1"), ("X", "4")], [("X", "4"), ("B", "3")]]
    )
    payload = original.model_dump(mode="json")
    payload["items"][1][field] = "2"
    payload["items"][2][field] = later
    actual = resolve(DocumentExtraction.model_validate(payload), 2)
    assert len(actual.items) == (4 if later == "3" else 3)


def test_chain_does_not_erase_a_known_quantity_conflict() -> None:
    _, original, _ = synthetic_pages(
        [
            [("A", "1"), ("X", "4"), ("Y", "5")],
            [("X", "4"), ("Y", "5"), ("Z", "6")],
            [("Y", "5"), ("Z", "6"), ("B", "2")],
        ]
    )
    payload = original.model_dump(mode="json")
    payload["items"][2]["quantity"] = "1"
    payload["items"][6]["quantity"] = "2"
    actual = resolve(DocumentExtraction.model_validate(payload), 3)
    assert [o.status for o in actual.overlaps] == ["merged", "possible"]
    assert len(actual.items) == 7


def test_three_page_chain_retains_every_source_and_known_values() -> None:
    _, original, _ = synthetic_pages(
        [
            [("A", "1"), ("X", "4"), ("Y", "5")],
            [("X", "4"), ("Y", "5"), ("Z", "6")],
            [("Y", "5"), ("Z", "6"), ("B", "2")],
        ]
    )
    payload = original.model_dump(mode="json")
    payload["items"][4]["quantity"] = "2"
    actual = resolve(DocumentExtraction.model_validate(payload), 3)
    assert len(actual.items) == 5
    assert actual.items[2].quantity == Decimal("2")
    assert len(actual.items[2].sources) == 3
    assert sum(len(item.sources) for item in actual.items) == 9
    assert [o.status for o in actual.overlaps] == ["merged", "merged"]


def test_maximum_observations_keep_all_ambiguous_candidates_in_one_record() -> None:
    _, original, _ = synthetic_pages([[("X", "1")] * 250, [("X", "1")] * 250])
    actual = resolve(original, 2)
    assert actual.items == original.items
    assert len(actual.overlaps) == 1 and actual.overlaps[0].status == "possible"
    assert actual.overlaps[0].earlier_line_indexes == list(range(250))
    assert actual.overlaps[0].later_line_indexes == list(range(250))


def test_resolved_model_is_revalidated_before_returning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    files, original, provider = overlap_fixture()
    invalid = original.model_copy(update={"raw_text": 42})
    monkeypatch.setattr(ocr, "resolve_overlaps", lambda *args, **kwargs: invalid)
    with pytest.raises(ExtractionError, match="^extraction_failed$"):
        asyncio.run(extract_document(provider, files, bundle_id=BUNDLE_ID))


def test_unknown_provenance_is_retained_without_matching() -> None:
    _, original, _ = synthetic_pages([[("A", "1"), ("A", "1")]])
    original.items[0].sources.clear()
    actual = resolve(original, 1)
    assert len(actual.items) == 2 and actual.overlaps == []


def test_adversarial_source_text_is_inert_and_private(
    caplog: pytest.LogCaptureFixture,
) -> None:
    files, original, _ = synthetic_pages(
        [[("A", "1"), (ADVERSARIAL_TEXT, "4")], [(ADVERSARIAL_TEXT, "4"), ("B", "2")]]
    )
    result = asyncio.run(
        extract_document(ResultProvider(original), files, bundle_id=BUNDLE_ID)
    )
    assert len(result.normalized_output.items) == 3
    for source in result.normalized_output.items[1].sources:
        assert source.raw_text == f"{ADVERSARIAL_TEXT} 4"
        assert "SYNTHETIC" not in repr(source) + str(source)
    assert "SYNTHETIC" not in caplog.text + repr(result)


def source_payload(**changes: Any) -> dict[str, Any]:
    return {
        "evidence_file_id": str(FILE_ID),
        "line_index": 0,
        "confidence": "1",
        **changes,
    }


@pytest.mark.parametrize(
    "changes",
    [
        {"evidence_file_id": "x"},
        {"line_index": -1},
        {"line_index": True},
        {"line_index": "0"},
        {"line_index": 0.0},
        {"confidence": "1.01"},
        {"confidence": 0.5},
        {"confidence": "NaN"},
        {"raw_text": "x" * 4097},
        {"unexpected": "private"},
        {"bounding_box": ["0", "0", "1"]},
        {"bounding_box": ["0", "0", "1", "1", "1"]},
        {"bounding_box": [0.0, "0", "1", "1"]},
        {"bounding_box": [0, "0", "1", "1"]},
        {"bounding_box": ["-0.1", "0", "1", "1"]},
        {"bounding_box": ["0", "1.1", "1", "1"]},
        {"bounding_box": ["0", "0", "0", "1"]},
        {"bounding_box": ["0", "0", "1", "0"]},
        {"bounding_box": ["0.1", "0", "1", "1"]},
        {"bounding_box": ["0", "0.1", "1", "1"]},
        {"bounding_box": ["NaN", "0", "1", "1"]},
    ],
)
def test_source_contract_rejects_invalid_values(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ExtractedItemSource.model_validate_json(json.dumps(source_payload(**changes)))


def test_box_bounds_are_exact_even_with_low_decimal_precision() -> None:
    with localcontext() as context:
        context.prec = 2
        source = ExtractedItemSource.model_validate(
            source_payload(bounding_box=["0.125", "0.25", "0.875", "0.75"])
        )
        assert source.bounding_box == list(
            map(Decimal, ["0.125", "0.25", "0.875", "0.75"])
        )
        with pytest.raises(ValidationError):
            ExtractedItemSource.model_validate(
                source_payload(
                    bounding_box=["0.125", "0.25", "0.8750000000001", "0.75"]
                )
            )


def overlap_payload(**changes: Any) -> dict[str, Any]:
    return {
        "earlier_file_id": str(FILE_ID),
        "later_file_id": str(UUID(int=99)),
        "earlier_line_indexes": [0],
        "later_line_indexes": [1],
        "status": "merged",
        **changes,
    }


@pytest.mark.parametrize(
    "changes",
    [
        {"later_file_id": str(FILE_ID)},
        {"earlier_line_indexes": []},
        {"earlier_line_indexes": [-1]},
        {"later_line_indexes": [True]},
        {"later_line_indexes": ["0"]},
        {"later_line_indexes": [1, 1]},
        {"later_line_indexes": [2, 1]},
        {"later_line_indexes": [0, 1]},
        {"later_line_indexes": list(range(501))},
        {"status": "approved"},
        {"method": "fuzzy"},
        {"unexpected": "private"},
    ],
)
def test_overlap_record_bounds(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ExtractionOverlap.model_validate(overlap_payload(**changes))


def test_source_and_overlap_counts_and_foreign_overlap_ids() -> None:
    with pytest.raises(ValidationError):
        DocumentExtraction.model_validate(
            {
                "items": [
                    {
                        "raw_description": "A",
                        "confidence": "1",
                        "sources": [source_payload()] * 21,
                    }
                ]
            }
        )
    with pytest.raises(ValidationError):
        DocumentExtraction.model_validate({"overlaps": [overlap_payload()] * 39})
    for field in ("earlier_file_id", "later_file_id"):
        with pytest.raises(ValidationError):
            ExtractionOverlap.model_validate(
                overlap_payload(**{field: str(UUID(int=100))}),
                context={"file_ids": {str(FILE_ID), str(UUID(int=99))}},
            )


@pytest.mark.parametrize(
    ("shape", "kept"),
    [
        # One item printed over two lines, e.g. a name above "2 @ 1.99".
        ("multi_line", 6),
        # Two items citing one line: neither can be proven a duplicate.
        ("duplicate_line", 6),
        # One item citing two photos: kept, and the line it shares is not merged.
        ("premerged", 7),
    ],
)
def test_irregular_citations_keep_every_item_and_merge_only_clear_lines(
    shape: str, kept: int
) -> None:
    files, original, _ = overlap_fixture()
    payload = original.model_dump(mode="json")
    items = payload["items"]
    if shape == "multi_line":
        items[1]["sources"].append({**items[1]["sources"][0], "line_index": 9})
    elif shape == "duplicate_line":
        items[1]["sources"] = items[0]["sources"]
    else:
        items[0]["sources"] += items[3]["sources"]
    result = asyncio.run(
        extract_document(
            ResultProvider(DocumentExtraction.model_validate(payload)),
            files,
            bundle_id=BUNDLE_ID,
        )
    ).normalized_output
    names = [item.raw_description.strip().casefold() for item in result.items]
    assert len(names) == kept
    assert {"bananas", "milk", "shampoo", "synthetic widget"} <= set(names)
    assert names.count("soap") == 1
    assert names.count("toothpaste") == (2 if shape == "premerged" else 1)
    assert [overlap.status for overlap in result.overlaps] == (
        ["merged"] if shape == "premerged" else ["merged", "merged"]
    )


@pytest.mark.parametrize("invalid", ["overlaps", "foreign"])
def test_provider_observation_validation_is_sanitized(invalid: str) -> None:
    files, original, _ = overlap_fixture()
    payload = original.model_dump(mode="json")
    if invalid == "overlaps":
        payload["overlaps"] = [
            overlap_payload(
                earlier_file_id=str(files[0].file_id),
                later_file_id=str(files[1].file_id),
            )
        ]
    else:
        payload["items"][0]["sources"][0]["evidence_file_id"] = str(UUID(int=999))
    with pytest.raises(ExtractionError, match="^extraction_failed$"):
        asyncio.run(
            extract_document(
                ResultProvider(DocumentExtraction.model_validate(payload)),
                files,
                bundle_id=BUNDLE_ID,
            )
        )

"""Export scalar boundaries preserve exact values and spreadsheet safety."""

import io
from datetime import date

import pytest

from app.exports.service import (
    InvalidExportRange,
    csv_cell,
    export_chunks,
    export_range,
)


@pytest.mark.parametrize("prefix", ["=", "+", "-", "@", "\t", "\r"])
def test_csv_formula_prefixes(prefix: str) -> None:
    assert csv_cell(prefix + "synthetic") == "'" + prefix + "synthetic"
    assert csv_cell("safe," + prefix + "\ntext") == "safe," + prefix + "\ntext"


def test_csv_null_and_decimal_string() -> None:
    assert csv_cell(None) == ""
    assert csv_cell("0.0001") == "0.0001"


@pytest.mark.parametrize(
    ("first", "last", "valid"),
    [
        ("2021-01-01", "2025-12-31", True),
        ("2021-01-01", "2026-01-01", False),
        ("2024-02-29", "2029-02-27", True),
        ("2024-02-29", "2029-02-28", False),
        ("2026-08-01", "2026-07-31", False),
        ("9998-01-01", "9999-12-31", True),
    ],
)
def test_range_limit(first: str, last: str, valid: bool) -> None:
    dates = date.fromisoformat(first), date.fromisoformat(last)
    if valid:
        assert export_range(*dates) == dates
    else:
        with pytest.raises(InvalidExportRange):
            export_range(*dates)


def test_chunk_iterator_closes_on_cancel_and_completion() -> None:
    spool = io.BytesIO(b"a" * 100_000)
    stream = export_chunks(spool)
    assert len(next(stream)) == 64 * 1024
    stream.close()
    assert spool.closed
    completed = io.BytesIO(b"data")
    assert b"".join(export_chunks(completed)) == b"data"
    assert completed.closed


@pytest.mark.parametrize("after_start", [False, True])
def test_response_closes_on_interrupted_send(after_start: bool) -> None:
    import asyncio
    from typing import Any

    from app.exports.http import _ExportResponse

    spool = io.BytesIO(b"a" * 100_000)
    response = _ExportResponse(spool, format="csv", filename="synthetic.csv")

    async def receive() -> Any:
        return {"type": "http.disconnect"}

    async def send(message: Any) -> None:
        if not after_start or message["type"] == "http.response.body":
            raise RuntimeError("Synthetic disconnected writer")

    with pytest.raises(RuntimeError):
        asyncio.run(
            response({"type": "http", "asgi": {"spec_version": "2.4"}}, receive, send)
        )
    assert spool.closed

from datetime import date, datetime

import pytest

from app.reports.contracts import InvalidReportRequest
from app.reports.range_contracts import report_range


@pytest.mark.parametrize(
    ("first", "last"),
    [
        ("2025-01-01", "2026-12-31"),
        ("2024-02-29", "2024-02-29"),
        ("0001-01-01", "0001-01-31"),
        ("9999-12-01", "9999-12-31"),
    ],
)
def test_report_range_inclusive_calendar_month_bound(first: str, last: str) -> None:
    expected = (date.fromisoformat(first), date.fromisoformat(last))
    assert report_range(first, last) == expected
    assert report_range(*expected) == expected


@pytest.mark.parametrize(
    ("first", "last"),
    [
        ("2025-01-31", "2027-01-01"),
        ("2026-08-31", "2026-08-30"),
        ("2026-2-01", "2026-02-28"),
        ("20260201", "2026-02-28"),
        ("2026-W01-1", "2026-02-28"),
        ("0000-01-01", "0001-01-01"),
        ("2026-01-01T00:00:00Z", "2026-02-28"),
        (None, "2026-02-28"),
        (datetime(2026, 1, 1), date(2026, 2, 28)),
    ],
)
def test_report_range_rejects_invalid_and_unbounded_values(
    first: object, last: object
) -> None:
    with pytest.raises(InvalidReportRequest):
        report_range(first, last)

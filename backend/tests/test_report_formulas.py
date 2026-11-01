from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import Engine, Numeric, literal, select, union_all

from app.reports.formulas import apportion


@pytest.mark.parametrize(
    ("amount", "weights", "expected"),
    [
        ("10", ("10", "20", "30"), ("1.6667", "3.3333", "5")),
        ("0.0002", ("1", "1", "1"), ("0.0001", "0.0001", "0")),
        ("0", ("1", "2"), ("0", "0")),
        ("0.0001", ("0.0001", "0.0002"), ("0", "0.0001")),
        (
            "999999999999999.9999",
            ("999999999999999.9998", "0.0001"),
            ("999999999999999.9998", "0.0001"),
        ),
    ],
)
def test_largest_remainder_formula_exact_conservation(
    postgres_engine: Engine,
    amount: str,
    weights: tuple[str, ...],
    expected: tuple[str, ...],
) -> None:
    rows = union_all(
        *[
            select(
                literal(1).label("pool"),
                literal(UUID(int=i + 1)).label("recipient"),
                literal(Decimal(amount), Numeric()).label("amount"),
                literal(Decimal(weight), Numeric()).label("weight"),
            )
            for i, weight in reversed(list(enumerate(weights)))
        ]
    ).cte("weights")
    result = apportion(rows, partition=("pool",), key="recipient", name="shares")
    with postgres_engine.connect() as connection:
        shares = list(
            connection.scalars(select(result.c.share).order_by(result.c.recipient))
        )
    assert shares == [Decimal(value) for value in expected]
    assert sum(shares) == Decimal(amount)

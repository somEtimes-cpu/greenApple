"""Exact Decimal-only binding for the transaction NUMERIC(19,4) column.

This protects SQLAlchemy typed writes, not PostgreSQL's raw SQL coercion.
"""

from decimal import Context, Decimal, DecimalException, localcontext

from sqlalchemy import Numeric
from sqlalchemy.engine import Dialect
from sqlalchemy.types import TypeDecorator


class TransactionAmount(TypeDecorator[Decimal]):
    impl = Numeric(19, 4, asdecimal=True)
    cache_ok = True

    def process_bind_param(self, value: object, dialect: Dialect) -> Decimal | None:
        if value is None:
            return None
        if (
            not isinstance(value, Decimal)
            or not value.is_finite()
            or value < Decimal(0)
            or value > Decimal("999999999999999.9999")
        ):
            raise ValueError("Invalid transaction amount")
        if value.is_zero():
            return Decimal("0.0000")
        try:
            with localcontext(Context(prec=19)):
                canonical = value.quantize(Decimal("0.0001"))
                if canonical == value:
                    return canonical
        except DecimalException:
            pass
        raise ValueError("Invalid transaction amount")

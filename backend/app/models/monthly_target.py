"""One optional, exact reference per authorized ledger/month/currency."""

from datetime import date, datetime
from decimal import Context, Decimal, DecimalException, localcontext
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CHAR,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKeyConstraint,
    Numeric,
    Text,
    UniqueConstraint,
    Uuid,
    column,
    extract,
)
from sqlalchemy.engine import Dialect
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql.functions import FunctionElement
from sqlalchemy.types import TypeDecorator

from app.db.base import Base


class TargetAmount(TypeDecorator[Decimal]):
    impl = Numeric(19, 4, asdecimal=True)
    cache_ok = True

    def process_bind_param(self, value: object, dialect: Dialect) -> Decimal | None:
        if value is None:
            return None
        if (
            not isinstance(value, Decimal)
            or not value.is_finite()
            or value < 0
            or value > Decimal("999999999999999.9999")
        ):
            raise ValueError("Invalid monthly target amount")
        if value.is_zero():
            return Decimal("0.0000")
        try:
            with localcontext(Context(prec=19)):
                canonical = value.quantize(Decimal("0.0001"))
                if canonical == value:
                    return canonical
        except DecimalException:
            pass
        raise ValueError("Invalid monthly target amount")


class TargetStatementTimestamp(FunctionElement[datetime]):
    type = DateTime(timezone=True)
    inherit_cache = True


@compiles(TargetStatementTimestamp)
def _statement_timestamp(element: Any, compiler: Any, **kwargs: Any) -> str:
    return "statement_timestamp()"


@compiles(TargetStatementTimestamp, "sqlite")
def _sqlite_timestamp(element: Any, compiler: Any, **kwargs: Any) -> str:
    return "CURRENT_TIMESTAMP"


class MonthlyTarget(Base):
    __tablename__ = "monthly_targets"
    __table_args__ = (
        CheckConstraint(
            "target_amount >= 0 AND target_amount <= 999999999999999.9999",
            name="ck_monthly_targets_amount_bounds",
        ),
        CheckConstraint(
            "month >= '0001-01-01' AND month <= '9999-12-01'",
            name="ck_monthly_targets_month_bounds",
        ),
        CheckConstraint(
            extract("day", column("month")) == 1,
            name="ck_monthly_targets_month_first_day",
        ),
        CheckConstraint(
            "length(currency) = 3 AND "
            "substr(currency, 1, 1) IN ('A','B','C','D','E','F','G',"
            "'H','I','J','K','L','M','N','O','P','Q','R','S','T','U','V','W',"
            "'X','Y','Z') AND "
            "substr(currency, 2, 1) IN ('A','B','C','D','E','F','G',"
            "'H','I','J','K','L','M','N','O','P','Q','R','S','T','U','V','W',"
            "'X','Y','Z') AND "
            "substr(currency, 3, 1) IN ('A','B','C','D','E','F','G',"
            "'H','I','J','K','L','M','N','O','P','Q','R','S','T','U','V','W',"
            "'X','Y','Z')",
            name="ck_monthly_targets_currency_shape",
        ),
        CheckConstraint(
            "notes IS NULL OR (length(trim(notes)) > 0 AND length(notes) <= 500)",
            name="ck_monthly_targets_notes_nonblank_length",
        ),
        ForeignKeyConstraint(
            ["ledger_id"],
            ["ledgers.id"],
            name="fk_monthly_targets_ledger",
            ondelete="NO ACTION",
            onupdate="NO ACTION",
            deferrable=False,
        ),
        UniqueConstraint(
            "ledger_id",
            "month",
            "currency",
            name="uq_monthly_targets_ledger_month_currency",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    ledger_id: Mapped[UUID] = mapped_column(Uuid)
    month: Mapped[date] = mapped_column(Date)
    target_amount: Mapped[Decimal] = mapped_column(TargetAmount())
    currency: Mapped[str] = mapped_column(CHAR(3))
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=TargetStatementTimestamp()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=TargetStatementTimestamp()
    )

    def __repr__(self) -> str:
        return "<private monthly target>"

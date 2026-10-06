from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CHAR,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class PaymentMethod(Base):
    __tablename__ = "payment_methods"
    __table_args__ = (
        CheckConstraint("type IN ('cash', 'card')", name="ck_payment_methods_type"),
        CheckConstraint(
            "(type = 'cash' AND last_four IS NULL AND network IS NULL "
            "AND institution IS NULL) OR "
            "(type = 'card' AND last_four IS NOT NULL AND length(last_four) = 4 AND "
            "replace(replace(replace(replace(replace(replace(replace(replace(replace(replace("
            "last_four, '0', ''), '1', ''), '2', ''), '3', ''), '4', ''), "
            "'5', ''), '6', ''), '7', ''), '8', ''), '9', '') = '')",
            name="ck_payment_methods_type_metadata",
        ),
        *(
            CheckConstraint(
                f"{field} IS NULL OR (length(trim({field})) > 0 "
                f"AND length({field}) <= {limit})",
                name=f"ck_payment_methods_{field}_nonblank_length",
            )
            for field, limit in (
                ("network", 32),
                ("nickname", 100),
                ("institution", 120),
            )
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    ledger_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("ledgers.id"), nullable=False
    )
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    network: Mapped[str | None] = mapped_column(String(32))
    nickname: Mapped[str | None] = mapped_column(String(100))
    last_four: Mapped[str | None] = mapped_column(CHAR(4))
    institution: Mapped[str | None] = mapped_column(String(120))
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


Index("ix_payment_methods_ledger_id", PaymentMethod.ledger_id)
Index(
    "ux_payment_methods_ledger_id_id",
    PaymentMethod.ledger_id,
    PaymentMethod.id,
    unique=True,
)
Index(
    "ux_payment_methods_ledger_cash",
    PaymentMethod.ledger_id,
    unique=True,
    postgresql_where=PaymentMethod.type == "cash",
    sqlite_where=PaymentMethod.type == "cash",
)

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import (
    CHAR,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.transaction_amount import TransactionAmount


class TransactionDirection(StrEnum):
    INFLOW = "inflow"
    OUTFLOW = "outflow"


class TransactionKind(StrEnum):
    PURCHASE = "purchase"
    INCOME = "income"
    REFUND = "refund"
    REIMBURSEMENT = "reimbursement"
    TRANSFER = "transfer"
    ADJUSTMENT = "adjustment"


class TransactionStatus(StrEnum):
    CONFIRMED = "confirmed"
    VOIDED = "voided"


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        CheckConstraint(
            "(transaction_kind = 'purchase' AND direction = 'outflow') OR "
            "(transaction_kind IN ('income', 'refund', 'reimbursement') AND "
            "direction = 'inflow') OR transaction_kind IN ('transfer', 'adjustment')",
            name="ck_transactions_direction_kind",
        ),
        CheckConstraint(
            "amount >= 0 AND amount <= 999999999999999.9999",
            name="ck_transactions_amount_bounds",
        ),
        CheckConstraint(
            "length(currency) = 3 AND "
            "substr(currency, 1, 1) IN ('A','B','C','D','E','F','G',"
            "'H','I','J','K','L',"
            "'M','N','O','P','Q','R','S','T','U','V','W','X','Y','Z') AND "
            "substr(currency, 2, 1) IN ('A','B','C','D','E','F','G',"
            "'H','I','J','K','L',"
            "'M','N','O','P','Q','R','S','T','U','V','W','X','Y','Z') AND "
            "substr(currency, 3, 1) IN ('A','B','C','D','E','F','G',"
            "'H','I','J','K','L',"
            "'M','N','O','P','Q','R','S','T','U','V','W','X','Y','Z')",
            name="ck_transactions_currency_shape",
        ),
        *(
            CheckConstraint(
                f"{field} IS NULL OR (length(trim({field})) > 0 "
                f"AND length({field}) <= 255)",
                name=f"ck_transactions_{field}_nonblank_length",
            )
            for field in ("merchant_display_name", "source_name")
        ),
        CheckConstraint(
            "notes IS NULL OR length(trim(notes)) > 0",
            name="ck_transactions_notes_nonblank",
        ),
        ForeignKeyConstraint(
            ["ledger_id", "merchant_id"],
            ["merchants.ledger_id", "merchants.id"],
            name="fk_transactions_ledger_merchant",
            ondelete="NO ACTION",
        ),
        ForeignKeyConstraint(
            ["ledger_id", "created_from_proposal_id"],
            ["transaction_proposals.ledger_id", "transaction_proposals.id"],
            name="fk_transactions_ledger_proposal",
            ondelete="NO ACTION",
        ),
        ForeignKeyConstraint(
            ["ledger_id", "payment_method_id"],
            ["payment_methods.ledger_id", "payment_methods.id"],
            name="fk_transactions_ledger_payment_method",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
            deferrable=False,
            match="SIMPLE",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    ledger_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("ledgers.id", onupdate="NO ACTION", ondelete="NO ACTION")
    )
    direction: Mapped[TransactionDirection] = mapped_column(
        Enum(
            TransactionDirection,
            values_callable=lambda values: [v.value for v in values],
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            length=16,
            name="ck_transactions_direction",
        )
    )
    transaction_kind: Mapped[TransactionKind] = mapped_column(
        Enum(
            TransactionKind,
            values_callable=lambda values: [v.value for v in values],
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            length=24,
            name="ck_transactions_kind",
        )
    )
    amount: Mapped[Decimal] = mapped_column(TransactionAmount())
    currency: Mapped[str] = mapped_column(CHAR(3))
    occurred_on: Mapped[date] = mapped_column(Date)
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    merchant_display_name: Mapped[str | None] = mapped_column(String(255))
    merchant_id: Mapped[UUID | None] = mapped_column(Uuid)
    source_name: Mapped[str | None] = mapped_column(String(255))
    payment_method_id: Mapped[UUID | None] = mapped_column(Uuid)
    notes: Mapped[str | None] = mapped_column(Text)
    created_from_proposal_id: Mapped[UUID | None] = mapped_column(Uuid)
    status: Mapped[TransactionStatus] = mapped_column(
        Enum(
            TransactionStatus,
            values_callable=lambda values: [v.value for v in values],
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            length=16,
            name="ck_transactions_status",
        ),
        server_default=text("'confirmed'"),
    )
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", onupdate="NO ACTION", ondelete="NO ACTION")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


Index(
    "ix_transactions_ledger_occurred_on_id",
    Transaction.ledger_id,
    Transaction.occurred_on.desc(),
    Transaction.id.desc(),
)
Index(
    "ix_transactions_ledger_payment_method",
    Transaction.ledger_id,
    Transaction.payment_method_id,
)

Index("ix_transactions_ledger_merchant", Transaction.ledger_id, Transaction.merchant_id)
Index(
    "ux_transactions_ledger_id_id", Transaction.ledger_id, Transaction.id, unique=True
)

Index(
    "uq_transactions_created_from_proposal",
    Transaction.created_from_proposal_id,
    unique=True,
    postgresql_where=Transaction.created_from_proposal_id.is_not(None),
    sqlite_where=Transaction.created_from_proposal_id.is_not(None),
)

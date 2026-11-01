from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    CHAR,
    CheckConstraint,
    Date,
    DateTime,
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


class ReimbursementGroup(Base):
    __tablename__ = "reimbursement_groups"
    __table_args__ = (
        CheckConstraint(
            "status IN ('open', 'submitted', 'partially_reimbursed', "
            "'reimbursed', 'closed', 'cancelled')",
            name="ck_reimbursement_groups_status",
        ),
        *(
            CheckConstraint(
                f"{field} >= 0 AND {field} <= 999999999999999.9999",
                name=f"ck_reimbursement_groups_{field}",
            )
            for field in ("submitted_amount", "approved_amount", "reimbursed_amount")
        ),
        CheckConstraint(
            "length(currency) = 3 AND "
            + " AND ".join(
                f"substr(currency, {position}, 1) IN "
                "('A','B','C','D','E','F','G','H','I','J','K','L','M','N',"
                "'O','P','Q','R','S','T','U','V','W','X','Y','Z')"
                for position in (1, 2, 3)
            ),
            name="ck_reimbursement_groups_currency_shape",
        ),
        CheckConstraint(
            "length(trim(name)) > 0 AND length(name) <= 255",
            name="ck_reimbursement_groups_name",
        ),
        Index("ux_reimbursement_groups_ledger_id_id", "ledger_id", "id", unique=True),
        Index("ix_reimbursement_groups_ledger_status_id", "ledger_id", "status", "id"),
        Index("ix_reimbursement_groups_creator", "created_by_user_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    ledger_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("ledgers.id", ondelete="NO ACTION")
    )
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text)
    group_type: Mapped[str | None] = mapped_column(String(64))
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(32), server_default=text("'open'"))
    submitted_amount: Mapped[Decimal | None] = mapped_column(TransactionAmount())
    approved_amount: Mapped[Decimal | None] = mapped_column(TransactionAmount())
    reimbursed_amount: Mapped[Decimal] = mapped_column(
        TransactionAmount(), server_default=text("0")
    )
    currency: Mapped[str] = mapped_column(CHAR(3))
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="NO ACTION")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ReimbursementExpense(Base):
    __tablename__ = "reimbursement_expenses"
    __table_args__ = (
        ForeignKeyConstraint(
            ["ledger_id", "reimbursement_group_id"],
            ["reimbursement_groups.ledger_id", "reimbursement_groups.id"],
            name="fk_reimbursement_expenses_ledger_group",
            ondelete="NO ACTION",
        ),
        ForeignKeyConstraint(
            ["ledger_id", "transaction_id"],
            ["transactions.ledger_id", "transactions.id"],
            name="fk_reimbursement_expenses_ledger_transaction",
            ondelete="NO ACTION",
        ),
        CheckConstraint(
            "reimbursable_amount >= 0 AND reimbursable_amount <= 999999999999999.9999",
            name="ck_reimbursement_expenses_amount",
        ),
        CheckConstraint(
            "claim_status IN ('planned', 'submitted', 'approved', "
            "'partially_approved', 'rejected', 'personal', 'unresolved')",
            name="ck_reimbursement_expenses_claim_status",
        ),
        Index(
            "ix_reimbursement_expenses_group",
            "ledger_id",
            "reimbursement_group_id",
            "transaction_id",
        ),
        Index(
            "ix_reimbursement_expenses_transaction",
            "ledger_id",
            "transaction_id",
            "reimbursement_group_id",
        ),
    )

    reimbursement_group_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    transaction_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    ledger_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("ledgers.id", ondelete="NO ACTION")
    )
    reimbursable_amount: Mapped[Decimal] = mapped_column(TransactionAmount())
    claim_status: Mapped[str] = mapped_column(
        String(32), server_default=text("'planned'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ReimbursementPayment(Base):
    __tablename__ = "reimbursement_payments"
    __table_args__ = (
        ForeignKeyConstraint(
            ["ledger_id", "reimbursement_group_id"],
            ["reimbursement_groups.ledger_id", "reimbursement_groups.id"],
            name="fk_reimbursement_payments_ledger_group",
            ondelete="NO ACTION",
        ),
        ForeignKeyConstraint(
            ["ledger_id", "transaction_id"],
            ["transactions.ledger_id", "transactions.id"],
            name="fk_reimbursement_payments_ledger_transaction",
            ondelete="NO ACTION",
        ),
        CheckConstraint(
            "applied_amount > 0 AND applied_amount <= 999999999999999.9999",
            name="ck_reimbursement_payments_amount",
        ),
        Index(
            "ix_reimbursement_payments_group",
            "ledger_id",
            "reimbursement_group_id",
            "transaction_id",
        ),
        Index(
            "ix_reimbursement_payments_transaction",
            "ledger_id",
            "transaction_id",
            "reimbursement_group_id",
        ),
    )

    reimbursement_group_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    transaction_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    ledger_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("ledgers.id", ondelete="NO ACTION")
    )
    applied_amount: Mapped[Decimal] = mapped_column(TransactionAmount())
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

from uuid import uuid4

from sqlalchemy import DateTime, create_engine
from sqlalchemy.orm import Session

from app.categories.defaults import DEFAULT_CATEGORIES
from app.db.base import Base
from app.models import Category, Ledger

GOLDEN_NAMES = (
    "Unclassified",
    "Food",
    "Grocery",
    "Gifts",
    "Health/Medical",
    "Home",
    "Transportation",
    "Personal",
    "Investment",
    "Utilities",
    "Travel",
    "Insurance",
    "Subscription",
    "Rent",
    "Other",
    "Paycheck",
    "Bonus",
    "Interest",
    "Reimbursement",
    "Refund",
    "Other Income",
)


def test_default_manifest_and_portable_category_model() -> None:
    assert DEFAULT_CATEGORIES == tuple(
        (name, "both" if i == 0 else "outflow" if i < 15 else "inflow", i == 0, i * 10)
        for i, name in enumerate(GOLDEN_NAMES)
    )
    engine = create_engine("sqlite://")
    try:
        Base.metadata.create_all(engine)
        with Session(engine) as session, session.begin():
            ledger = Ledger(id=uuid4(), name="Personal", timezone="UTC")
            session.add(ledger)
            session.flush()
            row = Category(ledger_id=ledger.id, name="Food", direction_scope="outflow")
            session.add(row)
            session.flush()
            assert (
                row.id and row.is_active and not row.is_system and row.sort_order == 0
            )
        for name in ("created_at", "updated_at"):
            column_type = Category.__table__.c[name].type
            assert isinstance(column_type, DateTime)
            assert column_type.timezone
        assert all(not column.nullable for column in Category.__table__.columns)
    finally:
        engine.dispose()

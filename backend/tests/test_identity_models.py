from uuid import uuid4

from sqlalchemy import DateTime, create_engine
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models import Ledger, LedgerMembership, User


def test_user_ledger_membership_can_be_persisted() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    user_id, ledger_id = uuid4(), uuid4()

    with Session(engine) as session:
        session.add(User(id=user_id, auth_subject="external-subject"))
        session.add(Ledger(id=ledger_id, name="Personal", timezone="America/Chicago"))
        session.add(
            LedgerMembership(user_id=user_id, ledger_id=ledger_id, role="owner")
        )
        session.commit()

        user = session.get(User, user_id)
        ledger = session.get(Ledger, ledger_id)
        membership = session.get(LedgerMembership, (ledger_id, user_id))
        assert user is not None and user.auth_subject == "external-subject"
        assert ledger is not None and ledger.base_currency == "USD"
        assert ledger.timezone == "America/Chicago"
        assert membership is not None and membership.role == "owner"


def test_timestamps_and_membership_lookup_index_are_declared() -> None:
    for model, names in (
        (User, ("created_at", "updated_at")),
        (Ledger, ("created_at", "updated_at")),
        (LedgerMembership, ("created_at",)),
    ):
        for name in names:
            column = model.__table__.c[name]
            assert isinstance(column.type, DateTime)
            assert column.type.timezone is True

    assert any(
        tuple(column.name for column in index.columns) == ("user_id",)
        for index in Base.metadata.tables["ledger_memberships"].indexes
    )

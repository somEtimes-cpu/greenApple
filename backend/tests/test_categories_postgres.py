from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, MetaData, Table, delete, func, insert, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.categories import defaults as categories
from app.categories.defaults import check_default_categories, seed_default_categories
from app.models import Category, Ledger, LedgerMembership, User
from app.provisioning import ProvisioningStateConflict


def owner(session: Session) -> tuple[UUID, UUID]:
    user_id, ledger_id = uuid4(), uuid4()
    # Historical migration fixtures must not RETURN newer server-default columns.
    session.execute(insert(User).values(id=user_id, auth_subject=str(user_id)))
    session.add(Ledger(id=ledger_id, name="Private", timezone="UTC"))
    session.flush()
    session.add(LedgerMembership(user_id=user_id, ledger_id=ledger_id, role="owner"))
    session.flush()
    return user_id, ledger_id


def test_category_constraints_and_ledger_scoping(postgres_engine: Engine) -> None:
    with Session(postgres_engine) as session, session.begin():
        _, ledger_id = owner(session)
        _, other_id = owner(session)
        first = Category(ledger_id=ledger_id, name="Food", direction_scope="outflow")
        session.add(first)
        session.flush()
        assert first.created_at.utcoffset() is not None
        assert first.updated_at.utcoffset() is not None
        assert first.is_active and not first.is_system and first.sort_order == 0
        for changes, state in [
            (
                {"name": "FOOD", "direction_scope": "inflow", "is_active": False},
                "23505",
            ),
            ({"direction_scope": "invalid"}, "23514"),
            ({"name": " "}, "23514"),
            ({"name": None}, "23502"),
            ({"ledger_id": uuid4()}, "23503"),
        ]:
            assert isinstance(changes, dict)
            with pytest.raises(DBAPIError) as error, session.begin_nested():
                session.execute(
                    insert(Category).values(
                        **{
                            "id": uuid4(),
                            "ledger_id": ledger_id,
                            "name": str(uuid4()),
                            "direction_scope": "both",
                            **changes,
                        }
                    )
                )
            assert getattr(error.value.orig, "sqlstate", None) == state
        session.add(Category(ledger_id=other_id, name="FOOD", direction_scope="inflow"))
        session.flush()
        assert session.scalar(select(func.count()).select_from(Category)) == 2
        session.rollback()


def test_seed_repeat_preserves_ids_and_metadata(postgres_engine: Engine) -> None:
    with Session(postgres_engine) as session, session.begin():
        user_id, ledger_id = owner(session)
        assert (
            seed_default_categories(
                session=session, user_id=user_id, ledger_id=ledger_id
            )
            == 21
        )
        rows = list(session.scalars(select(Category).order_by(Category.sort_order)))
        assert len(rows) == len({r.name.lower() for r in rows}) == 21
        unclassified = rows[0]
        assert (
            unclassified.name,
            unclassified.direction_scope,
            unclassified.is_system,
            unclassified.is_active,
        ) == ("Unclassified", "both", True, True)
        rows[1].is_active = False
        rows[1].sort_order = 777
        rows[1].name = "FOOD"
        session.add(Category(ledger_id=ledger_id, name="Extra", direction_scope="both"))
        session.flush()
        before = [(r.id, r.created_at, r.updated_at) for r in rows]
        assert (
            seed_default_categories(
                session=session, user_id=user_id, ledger_id=ledger_id
            )
            == 0
        )
        assert before == [(r.id, r.created_at, r.updated_at) for r in rows]
        assert not rows[1].is_active and rows[1].sort_order == 777
        assert session.scalar(select(func.count()).select_from(Category)) == 22
        session.rollback()


@pytest.mark.parametrize(
    "changes",
    [
        {"direction_scope": "inflow"},
        {"is_system": True},
        {
            "is_active": False,
            "name": "Unclassified",
            "direction_scope": "both",
            "is_system": True,
        },
    ],
)
def test_seed_partial_completion_and_conflict_rollback(
    postgres_engine: Engine, changes: dict[str, object]
) -> None:
    with Session(postgres_engine) as session, session.begin():
        user_id, ledger_id = owner(session)
        session.execute(
            insert(Category).values(
                **{
                    "ledger_id": ledger_id,
                    "name": "Food",
                    "direction_scope": "outflow",
                    **changes,
                }
            )
        )
        with pytest.raises(ProvisioningStateConflict), session.begin_nested():
            seed_default_categories(
                session=session, user_id=user_id, ledger_id=ledger_id
            )
        assert session.scalar(select(func.count()).select_from(Category)) == 1
        session.rollback()
    with Session(postgres_engine) as session, session.begin():
        user_id, ledger_id = owner(session)
        session.add(
            Category(ledger_id=ledger_id, name="FOOD", direction_scope="outflow")
        )
        session.flush()
        assert (
            seed_default_categories(
                session=session, user_id=user_id, ledger_id=ledger_id
            )
            == 20
        )
        check_default_categories(session=session, user_id=user_id, ledger_id=ledger_id)
        session.rollback()


def test_seed_requires_resolved_owner(postgres_engine: Engine) -> None:
    with Session(postgres_engine) as session, session.begin():
        user_id, ledger_id = owner(session)
        other_id, _ = owner(session)
        for candidate in (uuid4(), other_id):
            with pytest.raises(ProvisioningStateConflict):
                seed_default_categories(
                    session=session, user_id=candidate, ledger_id=ledger_id
                )
        membership = session.get(LedgerMembership, (ledger_id, user_id))
        assert membership is not None
        membership.role = "editor"
        session.flush()
        with pytest.raises(ProvisioningStateConflict):
            seed_default_categories(
                session=session, user_id=user_id, ledger_id=ledger_id
            )
        assert session.scalar(select(func.count()).select_from(Category)) == 0
        session.rollback()


def test_full_checker_still_requires_full_manifest(postgres_engine: Engine) -> None:
    with Session(postgres_engine) as session, session.begin():
        user_id, ledger_id = owner(session)
        seed_default_categories(session=session, user_id=user_id, ledger_id=ledger_id)
        session.execute(
            delete(Category).where(
                Category.ledger_id == ledger_id, Category.name == "Food"
            )
        )
        with pytest.raises(ProvisioningStateConflict):
            check_default_categories(
                session=session, user_id=user_id, ledger_id=ledger_id
            )
        session.rollback()


def test_system_checker_does_not_repair_or_require_food(
    postgres_engine: Engine,
) -> None:
    with Session(postgres_engine) as session, session.begin():
        user_id, ledger_id = owner(session)
        seed_default_categories(session=session, user_id=user_id, ledger_id=ledger_id)
        session.execute(
            delete(Category).where(
                Category.ledger_id == ledger_id, Category.name != "Unclassified"
            )
        )
        checker = getattr(categories, "check_system_fallback_category", None)
        assert callable(checker), "A read-only system fallback checker is required"
        before = session.execute(select(Category)).all()
        checker(session=session, user_id=user_id, ledger_id=ledger_id)
        assert session.execute(select(Category)).all() == before
        with pytest.raises(ProvisioningStateConflict):
            checker(session=session, user_id=uuid4(), ledger_id=ledger_id)
        session.rollback()


def test_category_upgrade_preserves_existing_identity_rows(
    postgres_engine: Engine,
) -> None:
    from conftest import migration_config

    from alembic import command

    config = migration_config(postgres_engine)
    with postgres_engine.connect() as connection:
        assert connection.scalar(select(func.count()).select_from(Category)) == 0
    command.downgrade(config, "20260928_0001")
    user_id = ledger_id = uuid4()
    try:
        with Session(postgres_engine) as session, session.begin():
            user_id, ledger_id = owner(session)
        with postgres_engine.connect() as connection:
            tables = [
                Table(name, MetaData(), autoload_with=connection)
                for name in ("users", "ledgers", "ledger_memberships")
            ]
            before = [connection.execute(select(table)).all() for table in tables]
        command.upgrade(config, "head")
        with postgres_engine.connect() as connection:
            after = [connection.execute(select(table)).all() for table in tables]
            assert before == after
            assert connection.scalar(select(func.count()).select_from(Category)) == 0
    finally:
        command.upgrade(config, "head")
        with postgres_engine.begin() as connection:
            connection.execute(
                delete(LedgerMembership).where(LedgerMembership.user_id == user_id)
            )
            connection.execute(delete(Ledger).where(Ledger.id == ledger_id))
            connection.execute(delete(User).where(User.id == user_id))


def test_migration_head_matches_model_metadata(postgres_engine: Engine) -> None:
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from app.db.base import Base

    with postgres_engine.connect() as connection:
        context = MigrationContext.configure(
            connection, opts={"compare_type": True, "compare_server_default": True}
        )
        assert compare_metadata(context, Base.metadata) == []

from collections.abc import Iterator
from contextlib import contextmanager
from importlib import import_module
from uuid import uuid4

import psycopg
import pytest
from conftest import _checked_test_database_url, _require_empty_schema, migration_config
from psycopg import sql
from sqlalchemy import Engine, create_engine, insert, inspect, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from test_categories_postgres import owner
from transaction_support import table_snapshot_rows

from alembic import command
from app.models import Category, Ledger, LedgerMembership, User


@contextmanager
def owned_database(parent: Engine) -> Iterator[Engine]:
    name = "greenapple_021_" + uuid4().hex + "_test"
    url = parent.url.set(database=name)
    _checked_test_database_url(url.render_as_string(hide_password=False))
    created = False
    engine = create_engine(url)
    try:
        with psycopg.connect(
            parent.url.set(drivername="postgresql").render_as_string(
                hide_password=False
            ),
            autocommit=True,
        ) as admin:
            admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
            created = True
        with engine.connect() as connection:
            _require_empty_schema(connection)
        yield engine
    finally:
        engine.dispose()
        if created:
            with psycopg.connect(
                parent.url.set(drivername="postgresql").render_as_string(
                    hide_password=False
                ),
                autocommit=True,
            ) as admin:
                admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))


def inventory(engine: Engine) -> list[tuple[object, ...]]:
    with engine.connect() as connection:
        return list(
            connection.execute(
                text(
                    "SELECT 'relation', c.relname, c.relkind::text, "
                    "coalesce(pg_get_indexdef(c.oid), '') "
                    "FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
                    "WHERE n.nspname='public' "
                    "UNION ALL SELECT 'column', c.relname, a.attname, "
                    "format_type(a.atttypid,a.atttypmod) || ':' || a.attnotnull::text "
                    "|| ':' || coalesce(pg_get_expr(d.adbin,d.adrelid), '') "
                    "FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid "
                    "JOIN pg_namespace n ON n.oid=c.relnamespace "
                    "LEFT JOIN pg_attrdef d ON d.adrelid=c.oid AND d.adnum=a.attnum "
                    "WHERE n.nspname='public' AND c.relkind IN ('r','p') "
                    "AND a.attnum>0 AND NOT a.attisdropped "
                    "UNION ALL SELECT 'constraint', con.conname, c.relname, "
                    "pg_get_constraintdef(con.oid) "
                    "FROM pg_constraint con JOIN pg_class c ON c.oid=con.conrelid "
                    "JOIN pg_namespace n ON n.oid=c.relnamespace "
                    "WHERE n.nspname='public' "
                    "ORDER BY 1,2,3,4"
                )
            ).tuples()
        )


def test_populated_predecessor_upgrade_and_exact_downgrade(
    postgres_engine: Engine,
) -> None:
    with owned_database(postgres_engine) as engine:
        config = migration_config(engine)
        command.upgrade(config, "20260930_0002")
        with Session(engine) as session, session.begin():
            _, ledger = owner(session)
            session.add(
                Category(ledger_id=ledger, name="Preserved", direction_scope="both")
            )
        before_schema = inventory(engine)

        def rows() -> list[object]:
            with engine.connect() as connection:
                return [
                    table_snapshot_rows(connection, "users")
                    if model is User
                    else list(
                        connection.execute(
                            select(model).order_by(*model.__table__.primary_key)
                        )
                    )
                    for model in (User, Ledger, LedgerMembership, Category)
                ]

        before = rows()
        command.upgrade(config, "20261005_0003")
        assert rows() == before
        method = import_module("app.models").PaymentMethod
        with engine.begin() as connection:
            assert not list(connection.execute(select(method)))
            connection.execute(insert(method).values(ledger_id=ledger, type="cash"))
        after_schema = inventory(engine)
        additions = [item for item in after_schema if item not in before_schema]
        assert {item[1] for item in additions} == {
            "payment_methods",
            "payment_methods_pkey",
            "payment_methods_ledger_id_fkey",
            "ix_payment_methods_ledger_id",
            "ux_payment_methods_ledger_cash",
            "ck_payment_methods_type",
            "ck_payment_methods_type_metadata",
            "ck_payment_methods_network_nonblank_length",
            "ck_payment_methods_nickname_nonblank_length",
            "ck_payment_methods_institution_nonblank_length",
        }
        assert all(item in after_schema for item in before_schema)
        command.downgrade(config, "20260930_0002")
        assert inventory(engine) == before_schema
        assert rows() == before
        command.upgrade(config, "20261005_0003")
        assert inventory(engine) == after_schema
        with engine.connect() as connection:
            assert not list(connection.execute(select(method)))


def test_cash_optional_singleton_including_inactive(postgres_engine: Engine) -> None:
    assert "payment_methods" in inspect(postgres_engine).get_table_names(), (
        "Payment migration must exist"
    )
    method = import_module("app.models").PaymentMethod
    with Session(postgres_engine) as session, session.begin():
        _, ledger = owner(session)
        _, other = owner(session)
        assert not list(
            session.scalars(select(method).where(method.ledger_id == ledger))
        )
        cash = method(ledger_id=ledger, type="cash", active=False)
        session.add(cash)
        session.flush()
        assert (
            cash.created_at.utcoffset() is not None
            and cash.updated_at.utcoffset() is not None
        )
        with pytest.raises(DBAPIError) as caught, session.begin_nested():
            session.execute(insert(method).values(ledger_id=ledger, type="cash"))
        assert getattr(caught.value.orig, "sqlstate", None) == "23505"
        assert (
            getattr(getattr(caught.value.orig, "diag", None), "constraint_name", None)
            == "ux_payment_methods_ledger_cash"
        )
        session.add(method(ledger_id=other, type="cash"))
        session.flush()
        session.rollback()


def test_authoritative_metadata_constraints(postgres_engine: Engine) -> None:
    assert "payment_methods" in inspect(postgres_engine).get_table_names(), (
        "Payment migration must exist"
    )
    method = import_module("app.models").PaymentMethod
    with Session(postgres_engine) as session, session.begin():
        _, ledger = owner(session)
        for changes, state in [
            ({"last_four": None}, "23514"),
            ({"last_four": "123"}, "23514"),
            ({"last_four": "123 "}, "23514"),
            ({"last_four": "１２３４"}, "23514"),
            ({"last_four": "1a34"}, "23514"),
            ({"last_four": "12345"}, "22001"),
            ({"type": "cash"}, "23514"),
            ({"type": "other"}, "23514"),
            ({"ledger_id": uuid4()}, "23503"),
            ({"nickname": " "}, "23514"),
            ({"network": "a" * 33}, "22001"),
            ({"institution": " "}, "23514"),
        ]:
            assert isinstance(changes, dict)
            with pytest.raises(DBAPIError) as caught, session.begin_nested():
                session.execute(
                    insert(method).values(
                        **{
                            "ledger_id": ledger,
                            "type": "card",
                            "last_four": "0012",
                            **changes,
                        }
                    )
                )
            assert getattr(caught.value.orig, "sqlstate", None) == state
        session.rollback()


def test_identical_cards_are_distinct_rows(postgres_engine: Engine) -> None:
    assert "payment_methods" in inspect(postgres_engine).get_table_names(), (
        "Payment migration must exist"
    )
    method = import_module("app.models").PaymentMethod
    with Session(postgres_engine) as session, session.begin():
        _, ledger = owner(session)
        rows = [
            method(ledger_id=ledger, type="card", last_four="0012", nickname="Same")
            for _ in range(2)
        ]
        session.add_all(rows)
        session.flush()
        assert rows[0].id != rows[1].id and rows[0].last_four == "0012"
        assert rows[0].active
        session.rollback()

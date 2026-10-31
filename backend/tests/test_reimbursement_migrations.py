"""Additive, populated reimbursement migration and structural tenant fences."""

from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from conftest import migration_config
from sqlalchemy import (
    Connection,
    Engine,
    MetaData,
    Numeric,
    Table,
    create_engine,
    delete,
    insert,
    inspect,
    select,
)
from sqlalchemy.exc import DBAPIError, StatementError
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema, DropSchema
from test_categories_postgres import owner

from alembic import command
from app.db.base import Base
from app.models import (
    ReimbursementExpense,
    ReimbursementGroup,
    ReimbursementPayment,
    Transaction,
    TransactionRelation,
)


def assert_rejected(
    connection: Connection, table: Table, values: dict[str, object]
) -> None:
    with pytest.raises(StatementError), connection.begin_nested():
        connection.execute(insert(table).values(values))


def roundtrip(engine: Engine) -> None:
    config = migration_config(engine)
    command.upgrade(config, "20261101_0020")
    with Session(engine) as session, session.begin():
        actor, ledger = owner(session)
        other_actor, other = owner(session)
        expense, payment, foreign = uuid4(), uuid4(), uuid4()
        for key, ledger_id, user_id, direction, kind in (
            (expense, ledger, actor, "outflow", "purchase"),
            (payment, ledger, actor, "inflow", "reimbursement"),
            (foreign, other, other_actor, "outflow", "purchase"),
        ):
            session.execute(
                insert(Transaction).values(
                    id=key,
                    ledger_id=ledger_id,
                    created_by_user_id=user_id,
                    direction=direction,
                    transaction_kind=kind,
                    amount=Decimal("15.0001"),
                    currency="USD",
                    occurred_on=date(2026, 11, 1),
                    notes="Synthetic preserved transaction",
                )
            )
        session.execute(
            insert(TransactionRelation).values(
                ledger_id=ledger,
                from_transaction_id=expense,
                to_transaction_id=payment,
                relation_type="related_to",
                created_by_user_id=actor,
            )
        )
    prior = MetaData()
    prior.reflect(engine)
    prior.remove(prior.tables["alembic_version"])
    with engine.connect() as connection:
        before = {
            table.name: connection.execute(select(table)).all()
            for table in prior.sorted_tables
        }
    command.upgrade(config, "20261101_0022")
    command.upgrade(config, "20261101_0022")
    with engine.begin() as connection:
        if engine.dialect.name == "sqlite":
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
        else:
            assert (
                compare_metadata(MigrationContext.configure(connection), Base.metadata)
                == []
            )
        groups = Base.metadata.tables["reimbursement_groups"]
        raw_groups = groups.to_metadata(MetaData())
        amounts = ("submitted_amount", "approved_amount", "reimbursed_amount")
        for field in amounts:
            raw_groups.c[field].type = Numeric(19, 4)
        group_id, other_group_id = uuid4(), uuid4()
        group_values: dict[str, object] = {
            "id": group_id,
            "ledger_id": ledger,
            "name": "Synthetic claim",
            "currency": "USD",
            "created_by_user_id": actor,
        }
        invalid_groups: list[dict[str, object]] = [
            {"ledger_id": None},
            {"ledger_id": uuid4()},
            {"created_by_user_id": None},
            {"created_by_user_id": uuid4()},
            {"name": " "},
            {"status": "partial"},
            {"currency": "usd"},
            {"currency": "US"},
            {"currency": "USD1"},
        ]
        invalid_groups.extend({field: Decimal("-0.0001")} for field in amounts)
        invalid_groups.extend({field: Decimal("1000000000000001")} for field in amounts)
        for invalid in invalid_groups:
            assert_rejected(connection, raw_groups, group_values | invalid)
        for field in amounts:
            assert_rejected(
                connection, groups, group_values | {field: Decimal("0.00001")}
            )
        connection.execute(insert(groups).values(group_values))
        group = connection.execute(select(groups)).mappings().one()
        assert group["status"] == "open"
        assert group["reimbursed_amount"] == Decimal("0.0000")
        assert group["submitted_amount"] is group["approved_amount"] is None
        assert group["closed_at"] is None
        assert group["created_at"] is not None and group["updated_at"] is not None
        if engine.dialect.name == "postgresql":
            assert group["created_at"].utcoffset() is not None
            assert group["updated_at"].utcoffset() is not None
        connection.execute(
            insert(groups).values(
                group_values
                | {
                    "id": other_group_id,
                    "ledger_id": other,
                    "created_by_user_id": other_actor,
                    "submitted_amount": Decimal("0.0001"),
                    "approved_amount": Decimal("0.0000"),
                }
            )
        )
        for model, transaction_id, amount_field in (
            (ReimbursementExpense, expense, "reimbursable_amount"),
            (ReimbursementPayment, payment, "applied_amount"),
        ):
            table = Base.metadata.tables[model.__tablename__]
            raw = table.to_metadata(MetaData())
            raw.c[amount_field].type = Numeric(19, 4)
            values: dict[str, object] = {
                "ledger_id": ledger,
                "reimbursement_group_id": group_id,
                "transaction_id": transaction_id,
                amount_field: Decimal("0.0001"),
            }
            invalid_members: list[dict[str, object]] = [
                {"ledger_id": None},
                {"ledger_id": other},
                {"ledger_id": uuid4()},
                {"reimbursement_group_id": other_group_id},
                {"reimbursement_group_id": uuid4()},
                {"transaction_id": foreign},
                {"transaction_id": uuid4()},
                {amount_field: None},
                {amount_field: Decimal("-0.0001")},
                {amount_field: Decimal("1000000000000001")},
            ]
            for invalid in invalid_members:
                assert_rejected(connection, raw, values | invalid)
            assert_rejected(
                connection, table, values | {amount_field: Decimal("0.00001")}
            )
            if model is ReimbursementPayment:
                assert_rejected(connection, raw, values | {amount_field: Decimal("0")})
            else:
                assert_rejected(connection, raw, values | {"claim_status": "unknown"})
                connection.execute(
                    insert(table).values(values | {amount_field: Decimal("0")})
                )
                assert connection.scalar(select(table.c.reimbursable_amount)) == 0
                connection.execute(delete(table))
            connection.execute(insert(table).values(values))
            row = connection.execute(select(table)).mappings().one()
            assert row[amount_field] == Decimal("0.0001")
            assert row["created_at"] is not None
            if model is ReimbursementExpense:
                assert row["claim_status"] == "planned"
            assert_rejected(connection, table, values)
            with pytest.raises(DBAPIError), connection.begin_nested():
                connection.execute(delete(groups).where(groups.c.id == group_id))
            with pytest.raises(DBAPIError), connection.begin_nested():
                connection.execute(
                    delete(Transaction).where(Transaction.id == transaction_id)
                )
        for table in prior.sorted_tables:
            assert connection.execute(select(table)).all() == before[table.name]
    command.downgrade(config, "20261101_0020")
    assert not {
        "reimbursement_groups",
        "reimbursement_expenses",
        "reimbursement_payments",
    }.intersection(inspect(engine).get_table_names())
    with engine.connect() as connection:
        if engine.dialect.name == "postgresql":
            assert compare_metadata(MigrationContext.configure(connection), prior) == []
        for table in prior.sorted_tables:
            assert connection.execute(select(table)).all() == before[table.name]
    command.upgrade(config, "20261101_0022")
    with engine.connect() as connection:
        for aggregate in (
            ReimbursementGroup,
            ReimbursementExpense,
            ReimbursementPayment,
        ):
            assert connection.execute(select(aggregate)).all() == []


def test_sqlite_reimbursement_roundtrip(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'reimbursements.sqlite'}")
    try:
        roundtrip(engine)
    finally:
        engine.dispose()


def test_postgres_reimbursement_roundtrip(postgres_engine: Engine) -> None:
    # Keep migration isolation inside the assigned database, never create another DB.
    schema = "pei_reimbursements_" + uuid4().hex
    with postgres_engine.begin() as connection:
        connection.execute(CreateSchema(schema))
    engine = create_engine(
        postgres_engine.url.update_query_dict({"options": f"-csearch_path={schema}"})
    )
    try:
        roundtrip(engine)
    finally:
        engine.dispose()
        with postgres_engine.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True))

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic
from uuid import uuid4

import pytest
from payment_method_support import methods
from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import DBAPIError
from test_transaction_schema_postgres import SchemaSetup, raw_insert
from test_transaction_schema_postgres import transaction_setup as _transaction_setup
from transaction_support import ensure, private_transaction_failures, transactions

from app.models import PaymentMethod, Transaction

transaction_setup = _transaction_setup
pytest_plugins = ["transaction_support"]


@pytest.mark.parametrize("operation", ["delete", "rekey"])
@pytest.mark.parametrize("first", ["child", "parent"])
@private_transaction_failures
def test_parent_child_fk_serialization(
    transaction_setup: SchemaSetup, operation: str, first: str
) -> None:
    setup = transaction_setup
    engine = setup.scenario.engine
    with methods(setup.scenario) as owned, transactions(setup.scenario) as facts:
        parent = owned.commit_method(
            ledger_id=setup.pair.a.ledger_id,
            type="card",
            last_four="7391",
            nickname="Private race payment",
        )
        replacement, child = uuid4(), uuid4()
        parent_statement = (
            delete(PaymentMethod).where(PaymentMethod.id == parent)
            if operation == "delete"
            else update(PaymentMethod)
            .where(PaymentMethod.id == parent)
            .values(id=replacement)
        )
        ready = Event()
        waiter_pid: list[int] = []

        def worker() -> str:
            with engine.connect() as connection:
                connection.execute(text("SET LOCAL lock_timeout='5s'"))
                connection.execute(text("SET LOCAL statement_timeout='10s'"))
                waiter_pid.append(
                    connection.execute(text("SELECT pg_backend_pid()")).scalar_one()
                )
                ready.set()
                try:
                    if first == "child":
                        connection.execute(parent_statement)
                    else:
                        raw_insert(
                            connection, setup, id=child, payment_method_id=parent
                        )
                    connection.commit()
                    return "committed"
                except DBAPIError as error:
                    state = getattr(error.orig, "sqlstate", None)
                    constraint = getattr(
                        getattr(error.orig, "diag", None), "constraint_name", None
                    )
                    connection.rollback()
                    return (
                        "fk_rejected"
                        if state == "23503"
                        and constraint == "fk_transactions_ledger_payment_method"
                        else "unexpected"
                    )

        with ThreadPoolExecutor(max_workers=1) as pool, engine.connect() as holder:
            future = None
            committed_parent = False
            try:
                holder.execute(text("SET LOCAL lock_timeout='5s'"))
                holder.execute(text("SET LOCAL statement_timeout='10s'"))
                holder_pid = holder.execute(
                    text("SELECT pg_backend_pid()")
                ).scalar_one()
                if first == "child":
                    raw_insert(holder, setup, id=child, payment_method_id=parent)
                else:
                    holder.execute(parent_statement)
                future = pool.submit(worker)
                ensure(ready.wait(3))
                deadline = monotonic() + 3
                blocked = False
                with engine.connect() as observer:
                    while monotonic() < deadline:
                        blockers = observer.execute(
                            text("SELECT pg_blocking_pids(:pid)"),
                            {"pid": waiter_pid[0]},
                        ).scalar_one()
                        if holder_pid in blockers:
                            blocked = True
                            break
                ensure(blocked)
                holder.commit()
                if first == "child":
                    facts._ids.append(child)  # Only after confirmed commit.
                else:
                    committed_parent = True
                ensure(future.result(timeout=12) == "fk_rejected")
                with engine.connect() as observer:
                    ensure(
                        observer.scalar(
                            select(Transaction.id).where(Transaction.id == child)
                        )
                        == (child if first == "child" else None)
                    )
                    ensure(
                        observer.scalar(
                            select(PaymentMethod.id).where(PaymentMethod.id == parent)
                        )
                        == (parent if first == "child" else None)
                    )
            finally:
                holder.rollback()
                if future is not None:
                    future.result(timeout=12)
                if committed_parent:
                    with engine.begin() as restore:
                        if operation == "rekey":
                            restore.execute(
                                update(PaymentMethod)
                                .where(PaymentMethod.id == replacement)
                                .values(id=parent)
                            )
                        else:
                            # Restore only the exact deleted setup key and metadata.
                            restore.execute(
                                text(
                                    "INSERT INTO payment_methods "
                                    "(id,ledger_id,type,last_four,nickname) "
                                    "VALUES (:id,:ledger,'card','7391',"
                                    "'Private race payment')"
                                ),
                                {"id": parent, "ledger": setup.pair.a.ledger_id},
                            )

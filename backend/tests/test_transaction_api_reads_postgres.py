from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from importlib import import_module
from threading import Event, get_ident
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, event, update
from sqlalchemy.orm import Session
from test_transaction_api_writes_postgres import children, data, save, services
from transaction_api_support import AggregateSetup, snapshot_aggregate_database
from transaction_support import ensure, private_transaction_failures

from app.models import (
    AuditEvent,
    Category,
    PaymentMethod,
    Transaction,
    TransactionAllocation,
)
from app.transactions.contracts import (
    TransactionDetail,
    TransactionListQuery,
    TransactionNotFound,
    TransactionPatch,
    TransactionStateConflict,
)
from app.transactions.cursor import decode_cursor

pytest_plugins = ["transaction_support", "transaction_api_support"]


def reads() -> Any:
    service = services()
    ensure(
        hasattr(service, "get_transaction") and hasattr(service, "list_transactions")
    )
    return service


def detail(setup: AggregateSetup, key: UUID, actor: str = "a") -> TransactionDetail:
    service, access = reads(), setup.access(actor)
    with Session(setup.engine) as session:
        return cast(
            TransactionDetail,
            service.get_transaction(access=access, session=session, transaction_id=key),
        )


def listing(
    setup: AggregateSetup, actor: str = "a", /, **changes: Any
) -> dict[str, Any]:
    service, access = reads(), setup.access(actor)
    token = changes.pop("token", None)
    query = TransactionListQuery.model_validate(changes)
    if token is not None:
        query = query.model_copy(
            update={"cursor": decode_cursor(token=token, access=access, query=query)}
        )
    with Session(setup.engine) as session:
        return cast(
            dict[str, Any],
            (
                service.list_transactions(access=access, session=session, query=query)
            ).model_dump(mode="json"),
        )


@private_transaction_failures
def test_detail_is_one_repeatable_read_snapshot(
    transaction_api_setup: AggregateSetup,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    setup = transaction_api_setup
    service = reads()
    old = save(setup, desired=data(setup, occurred_at="2026-01-02T12:00:00Z"))
    access = setup.access()
    loaded, resume = Event(), Event()
    reader: list[int] = []

    original = service._target

    def gate(**kwargs: Any) -> Any:
        # Pause after the real read/listener dispatch completes, not inside an
        # engine event collection that another operation's witness must alter.
        row = original(**kwargs)
        if reader and get_ident() == reader[0]:
            loaded.set()
            if not resume.wait(4):
                raise RuntimeError("Synthetic detail gate timed out")
        return row

    def read() -> TransactionDetail:
        reader.append(get_ident())
        with Session(setup.engine) as session:
            return cast(
                TransactionDetail,
                service.get_transaction(
                    access=access, session=session, transaction_id=old.id
                ),
            )

    with monkeypatch.context() as patch:
        patch.setattr(service, "_target", gate)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(read)
            try:
                ensure(loaded.wait(3) and not future.done())
                changed = save(
                    setup,
                    key=old.id,
                    desired=TransactionPatch.model_validate(
                        {
                            "amount": "13",
                            "currency": "EUR",
                            "transaction_kind": "adjustment",
                            "occurred_on": "2026-02-03",
                            "occurred_at": "2026-02-03T01:00:00Z",
                            "merchant_display_name": "Private new merchant",
                            "source_name": "Private new source",
                            "notes": "Private new detail notes",
                            "allocations": [
                                {
                                    "category_id": setup.categories["a"][1],
                                    "amount": "13",
                                }
                            ],
                        }
                    ),
                )
            finally:
                resume.set()
            ensure(
                (future.result(timeout=12)).model_dump(mode="json")
                == old.model_dump(mode="json")
            )
    ensure(
        (detail(setup, old.id)).model_dump(mode="json")
        == changed.model_dump(mode="json")
    )


@pytest.mark.parametrize(
    "case", ["zero", "voided", "empty", "unbalanced", "inactive", "legacy_text"]
)
@private_transaction_failures
def test_reads_preserve_representable_history_without_writes(
    transaction_api_setup: AggregateSetup, case: str
) -> None:
    setup = transaction_api_setup
    reads()
    if case in {"empty", "legacy_text"}:
        key = setup.commit_parent(
            **(
                {
                    "currency": "ZZZ",
                    "notes": "n" * 5000,
                    "merchant_display_name": "m" * 255,
                }
                if case == "legacy_text"
                else {}
            )
        )
    else:
        method = setup.payments.commit_method(
            ledger_id=setup.pair.a.ledger_id, type="cash"
        )
        extra: dict[str, Any] = (
            {"amount": "0", "allocations": []} if case == "zero" else {}
        )
        key = save(
            setup,
            desired=data(
                setup,
                payment_method_id=method,
                **extra,
            ),
        ).id
        if case == "voided":
            save(setup, key=key)
        elif case == "unbalanced":
            with setup.engine.begin() as connection:
                connection.execute(
                    update(TransactionAllocation)
                    .where(TransactionAllocation.transaction_id == key)
                    .values(amount=Decimal("1"))
                )
        elif case == "inactive":
            with setup.engine.begin() as connection:
                connection.execute(
                    update(Category)
                    .where(Category.id == setup.categories["a"][0])
                    .values(is_active=False)
                )
                connection.execute(
                    update(PaymentMethod)
                    .where(PaymentMethod.id == method)
                    .values(active=False)
                )
    before = snapshot_aggregate_database(setup.engine)
    body, page = (detail(setup, key)).model_dump(mode="json"), listing(setup)
    ensure(body["id"] == str(key) and len(page["transactions"]) == 1)
    ensure(
        body["allocations"]
        == [
            {
                "category_id": str(child["category_id"]),
                "amount": format(child["amount"], ".4f"),
            }
            for child in children(setup, key)
        ]
    )
    ensure(
        "notes" not in page["transactions"][0]
        and "allocations" not in page["transactions"][0]
        and set(page) == {"transactions", "next_cursor"}
    )
    ensure(snapshot_aggregate_database(setup.engine) == before)


@private_transaction_failures
def test_list_keyset_and_effective_filters(
    transaction_api_setup: AggregateSetup,
) -> None:
    setup = transaction_api_setup
    reads()
    method = setup.payments.commit_method(ledger_id=setup.pair.a.ledger_id, type="cash")
    keys = [
        save(
            setup,
            desired=data(
                setup,
                payment_method_id=method,
                occurred_on=f"2026-01-0{2 + index // 2}",
                direction="inflow" if index == 0 else "outflow",
                transaction_kind="transfer" if index == 0 else "purchase",
            ),
        ).id
        for index in range(5)
    ]
    foreign = save(setup, actor="b").id
    save(setup, key=keys[1])
    expected = sorted(
        keys,
        key=lambda key: (date(2026, 1, 2 + keys.index(key) // 2), key),
        reverse=True,
    )
    first = listing(setup, limit=2)
    second = listing(setup, limit=1, token=first["next_cursor"])
    final = listing(setup, limit=100, token=second["next_cursor"])
    actual = [
        UUID(row["id"])
        for page in (first, second, final)
        for row in page["transactions"]
    ]
    ensure(
        actual == expected and foreign not in actual and final["next_cursor"] is None
    )
    ensure(
        [UUID(row["id"]) for row in listing(setup, status="voided")["transactions"]]
        == [keys[1]]
    )
    ensure(len(listing(setup, status="confirmed")["transactions"]) == 4)
    ensure(len(listing(setup, kind="transfer")["transactions"]) == 1)
    ensure(listing(setup, direction="outflow", kind="income")["transactions"] == [])
    with setup.engine.begin() as connection:
        connection.execute(
            update(PaymentMethod).where(PaymentMethod.id == method).values(active=False)
        )
        connection.execute(
            update(Category)
            .where(Category.id == setup.categories["a"][0])
            .values(is_active=False)
        )
    filters = {
        "date_from": "2026-01-03",
        "date_to": "2026-01-03",
        "direction": "outflow",
        "kind": "purchase",
        "status": "confirmed",
        "category_id": setup.categories["a"][0],
        "payment_method_id": method,
    }
    ensure(
        {UUID(row["id"]) for row in listing(setup, **filters)["transactions"]}
        == set(keys[2:4])
    )
    foreign_method = setup.payments.commit_method(
        ledger_id=setup.pair.b.ledger_id, type="cash"
    )
    for field, foreign_id in (
        ("category_id", setup.categories["b"][0]),
        ("payment_method_id", foreign_method),
    ):
        ensure(
            listing(setup, **{field: foreign_id})["transactions"]
            == listing(setup, **{field: uuid4()})["transactions"]
            == []
        )
    before = snapshot_aggregate_database(setup.engine)
    for key in (foreign, uuid4()):
        with pytest.raises(TransactionNotFound):
            detail(setup, key)
    ensure(snapshot_aggregate_database(setup.engine) == before)


@private_transaction_failures
def test_cursor_anchor_can_be_deleted_and_page_limit_changed(
    transaction_api_setup: AggregateSetup,
) -> None:
    setup = transaction_api_setup
    reads()
    keys = [save(setup).id for _ in range(3)]
    first = listing(setup, limit=1)
    anchor = UUID(first["transactions"][0]["id"])
    with setup.engine.begin() as connection:
        connection.execute(delete(AuditEvent).where(AuditEvent.resource_id == anchor))
        connection.execute(
            delete(TransactionAllocation).where(
                TransactionAllocation.transaction_id == anchor
            )
        )
        connection.execute(delete(Transaction).where(Transaction.id == anchor))
    page = listing(setup, limit=100, token=first["next_cursor"])
    ensure(
        [UUID(row["id"]) for row in page["transactions"]]
        == sorted(set(keys) - {anchor}, reverse=True)
    )
    ensure(page["next_cursor"] is None)
    ensure(listing(setup, date_from="2027-01-01")["transactions"] == [])


@pytest.mark.parametrize("mode", ["detail", "list"])
@private_transaction_failures
def test_read_settings_and_bounded_scoped_query_shape(
    transaction_api_setup: AggregateSetup, mode: str
) -> None:
    setup = transaction_api_setup
    service = reads()
    key = save(setup).id
    if mode == "list":
        for index in range(40):
            setup.commit_parent(occurred_on=date(2026, 2, 1 + index % 20))
    access = setup.access()
    queries: list[tuple[str, Any]] = []

    def selected(
        connection: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if (
            "FROM transactions" in statement
            or "FROM transaction_allocations" in statement
        ):
            actual = connection.exec_driver_sql(
                "SELECT current_setting('transaction_isolation'), "
                "current_setting('transaction_read_only'), "
                "current_setting('TimeZone'), "
                "current_setting('lock_timeout'), current_setting('statement_timeout')"
            ).one()
            ensure(
                tuple(actual)
                == (
                    "repeatable read" if mode == "detail" else "read committed",
                    "on",
                    "UTC",
                    "5s",
                    "10s",
                )
            )
            queries.append((statement, parameters))

    event.listen(setup.engine, "after_cursor_execute", selected)
    try:
        with Session(setup.engine) as session:
            if mode == "detail":
                service.get_transaction(
                    access=access, session=session, transaction_id=key
                )
            else:
                service.list_transactions(
                    access=access,
                    session=session,
                    query=TransactionListQuery(
                        category_id=setup.categories["a"][0], limit=1
                    ),
                )
    finally:
        event.remove(setup.engine, "after_cursor_execute", selected)
    ensure(
        len(queries) == (2 if mode == "detail" else 1)
        and all(
            "FOR UPDATE" not in sql and "FOR SHARE" not in sql for sql, _ in queries
        )
    )
    if mode == "list":
        sql, params = queries[0]
        ensure(
            "EXISTS" in sql
            and "transaction_allocations.ledger_id =" in sql
            and "transaction_allocations.transaction_id = transactions.id" in sql
        )
        ensure("JOIN" not in sql and "transactions.notes" not in sql)
        ensure(
            "transactions.occurred_on DESC, transactions.id DESC" in sql
            and 2 in params.values()
        )
        with setup.engine.connect() as connection:
            plan = connection.exec_driver_sql(
                "EXPLAIN (FORMAT JSON) " + sql, params
            ).scalar_one()
            ensure(plan[0]["Plan"]["Node Type"] == "Limit")


@pytest.mark.parametrize("case", ["known_state", "defect"])
@private_transaction_failures
def test_read_known_state_conflict_is_not_arbitrary_defect_conversion(
    transaction_api_setup: AggregateSetup, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    setup = transaction_api_setup
    service = reads()
    key = save(setup).id
    original = service._public_parent

    def altered(row: Any) -> Any:
        if case == "defect":
            raise RuntimeError("Synthetic materialization defect")
        return original({**row, "amount": import_module("decimal").Decimal("NaN")})

    monkeypatch.setattr(service, "_public_parent", altered)
    before = snapshot_aggregate_database(setup.engine)
    with pytest.raises(
        TransactionStateConflict if case == "known_state" else RuntimeError
    ):
        detail(setup, key)
    ensure(snapshot_aggregate_database(setup.engine) == before)

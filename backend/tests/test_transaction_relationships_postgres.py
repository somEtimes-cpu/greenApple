from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from payment_method_support import methods
from sqlalchemy import delete, select, update
from test_category_http import HTTPSetup
from test_category_http import category_http_setup as _category_http_setup
from test_transaction_schema_postgres import SchemaSetup, raw_insert, rejected
from test_transaction_schema_postgres import transaction_setup as _transaction_setup
from transaction_support import (
    ensure,
    private_transaction_failures,
    snapshot_database,
    snapshot_transactions,
    transactions,
    unchanged,
)

from app.models import (
    PaymentMethod,
    Transaction,
    TransactionDirection,
    TransactionKind,
    User,
)

transaction_setup = _transaction_setup
pytest_plugins = ["transaction_support"]
category_http_setup = _category_http_setup


@pytest.mark.parametrize("method_kind", ["active_card", "inactive_card", "cash"])
@pytest.mark.parametrize("status", ["confirmed", "voided"])
@pytest.mark.parametrize("actor", ["a", "b"])
@pytest.mark.parametrize("write", ["insert", "payment_update", "ledger_update"])
@private_transaction_failures
def test_same_ledger_method_references(
    transaction_setup: SchemaSetup,
    method_kind: str,
    status: str,
    actor: str,
    write: str,
) -> None:
    setup = transaction_setup
    owner = setup.pair.a if actor == "a" else setup.pair.b
    other = setup.pair.b if actor == "a" else setup.pair.a
    with methods(setup.scenario) as owned:
        metadata: dict[str, object] = (
            {"type": "cash"}
            if method_kind == "cash"
            else {
                "type": "card",
                "last_four": "7391",
                "nickname": "Private payment",
                "active": method_kind == "active_card",
            }
        )
        own = owned.commit_method(ledger_id=owner.ledger_id, **metadata)
        foreign = owned.commit_method(ledger_id=other.ledger_id, **metadata)
        before = snapshot_database(setup.scenario.engine)
        with setup.scenario.engine.connect() as connection, connection.begin():
            row = raw_insert(
                connection,
                setup,
                ledger_id=owner.ledger_id,
                created_by_user_id=owner.user_id,
                payment_method_id=own,
                status=status,
            )
            for name, operation in zip(
                ("insert", "payment_update", "ledger_update"),
                (
                    lambda: raw_insert(
                        connection,
                        setup,
                        ledger_id=owner.ledger_id,
                        created_by_user_id=owner.user_id,
                        payment_method_id=foreign,
                        status=status,
                    ),
                    lambda: connection.execute(
                        update(Transaction)
                        .where(Transaction.id == row["id"])
                        .values(payment_method_id=foreign)
                    ),
                    lambda: connection.execute(
                        update(Transaction)
                        .where(Transaction.id == row["id"])
                        .values(ledger_id=other.ledger_id)
                    ),
                ),
                strict=True,
            ):
                if name != write:
                    continue
                local_before = list(
                    connection.execute(select(Transaction).order_by(Transaction.id))
                )
                rejected(
                    connection,
                    operation,
                    state="23503",
                    constraint="fk_transactions_ledger_payment_method",
                )
                ensure(
                    list(
                        connection.execute(select(Transaction).order_by(Transaction.id))
                    )
                    == local_before
                )
            ensure(
                raw_insert(
                    connection, setup, ledger_id=owner.ledger_id, payment_method_id=None
                )["payment_method_id"]
                is None
            )
            for field in ("ledger_id", "created_by_user_id"):
                rejected(
                    connection,
                    lambda: raw_insert(connection, setup, **{field: uuid4()}),
                    state="23503",
                )
            connection.rollback()
        ensure(snapshot_database(setup.scenario.engine) == before)


@private_transaction_failures
def test_historical_references_and_creator_provenance(
    transaction_setup: SchemaSetup,
) -> None:
    setup = transaction_setup
    with methods(setup.scenario) as owned, transactions(setup.scenario) as facts:
        key = owned.commit_method(
            ledger_id=setup.pair.a.ledger_id,
            type="card",
            last_four="7391",
            active=False,
        )
        facts.commit_transaction(
            ledger_id=setup.pair.a.ledger_id,
            created_by_user_id=setup.pair.a.user_id,
            direction=TransactionDirection.OUTFLOW,
            transaction_kind=TransactionKind.PURCHASE,
            amount=Decimal("682.1723"),
            currency="USD",
            occurred_on=date(2026, 1, 2),
            payment_method_id=key,
            notes="Private retained history",
        )
        before = snapshot_database(setup.scenario.engine)
        with setup.scenario.engine.connect() as connection, connection.begin():
            for statement in (
                delete(PaymentMethod).where(PaymentMethod.id == key),
                update(PaymentMethod).where(PaymentMethod.id == key).values(id=uuid4()),
                update(PaymentMethod)
                .where(PaymentMethod.id == key)
                .values(ledger_id=setup.pair.b.ledger_id),
            ):
                rejected(
                    connection,
                    lambda: connection.execute(statement),
                    state="23503",
                    constraint="fk_transactions_ledger_payment_method",
                )
            connection.rollback()
        ensure(snapshot_database(setup.scenario.engine) == before)
        setup.scenario.commit_membership_removal(
            user_id=setup.pair.a.user_id, ledger_id=setup.pair.a.ledger_id
        )
        historical = snapshot_transactions(setup.scenario.engine)
        with setup.scenario.engine.connect() as connection, connection.begin():
            rejected(
                connection,
                lambda: connection.execute(
                    delete(User).where(User.id == setup.pair.a.user_id)
                ),
                state="23503",
            )
            connection.rollback()
        unchanged(setup.scenario.engine, historical)
        with setup.scenario.engine.connect() as connection:
            ensure(
                connection.scalar(
                    select(PaymentMethod.active).where(PaymentMethod.id == key)
                )
                is False
            )
            ensure(
                not list(
                    connection.execute(
                        select(PaymentMethod).where(PaymentMethod.type == "cash")
                    )
                )
            )


@pytest.mark.parametrize("method_kind", ["card", "cash"])
@private_transaction_failures
def test_referenced_method_deactivation_preserves_transaction(
    category_http_setup: HTTPSetup, method_kind: str
) -> None:
    scenario, pair, client, token_for = category_http_setup
    with methods(scenario) as owned, transactions(scenario) as facts:
        metadata = (
            {"last_four": "7391", "nickname": "Private payment"}
            if method_kind == "card"
            else {}
        )
        key = owned.commit_method(
            ledger_id=pair.a.ledger_id, type=method_kind, **metadata
        )
        facts.commit_transaction(
            ledger_id=pair.a.ledger_id,
            created_by_user_id=pair.a.user_id,
            direction=TransactionDirection.OUTFLOW,
            transaction_kind=TransactionKind.PURCHASE,
            amount=Decimal("682.1723"),
            currency="USD",
            occurred_on=date(2026, 1, 2),
            payment_method_id=key,
            merchant_display_name="Private merchant",
            source_name="Private payer",
            notes="Private history",
        )
        before = snapshot_transactions(scenario.engine)
        path = f"/api/v1/ledgers/{pair.a.ledger_id}/payment-methods/{key}"
        headers = {"Authorization": "Bearer " + token_for(subject=pair.a.subject)}
        for _ in range(2):
            response = client.delete(path, headers=headers)
            ensure(response.status_code == 204)
            unchanged(scenario.engine, before)
        response = client.patch(path, headers=headers, json={"active": True})
        ensure(response.status_code == 200 and response.json()["id"] == str(key))
        unchanged(scenario.engine, before)
        scenario.commit_role_change(
            user_id=pair.a.user_id, ledger_id=pair.a.ledger_id, role="viewer"
        )
        ensure(client.delete(path, headers=headers).status_code == 403)
        unchanged(scenario.engine, before)

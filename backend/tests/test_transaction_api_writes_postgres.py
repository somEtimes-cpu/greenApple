import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal
from importlib import import_module, util
from threading import Event
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from conftest import migration_config
from payment_method_support import Methods
from sqlalchemy import create_engine, event, insert, select, text, update
from sqlalchemy.exc import DBAPIError, OperationalError, ProgrammingError, TimeoutError
from sqlalchemy.orm import Session
from tenant_support import TenantScenario
from test_payment_method_schema_postgres import owned_database
from transaction_api_support import AggregateSetup, snapshot_aggregate_database
from transaction_support import ensure, private_transaction_failures

from alembic import command
from app.allocation_contracts import AllocationCategoryNotFound, AllocationTotalMismatch
from app.auth.ledger import InsufficientLedgerRole
from app.models import (
    AuditEvent,
    Category,
    PaymentMethod,
    Transaction,
    TransactionAllocation,
    User,
)
from app.transaction_contracts import (
    InvalidTransactionRequest,
    TransactionCreate,
    TransactionNotFound,
    TransactionPatch,
    TransactionPaymentMethodIneligible,
    TransactionPaymentMethodNotFound,
    TransactionStateConflict,
    TransactionUnavailable,
    TransactionVoided,
)

pytest_plugins = ["transaction_support", "transaction_api_support"]


def services() -> Any:
    ensure(util.find_spec("app.transaction_service") is not None)
    return import_module("app.transaction_service")


def data(setup: AggregateSetup, actor: str = "a", **changes: Any) -> TransactionCreate:
    return TransactionCreate.model_validate(
        {
            "direction": "outflow",
            "transaction_kind": "purchase",
            "amount": "12",
            "currency": "USD",
            "occurred_on": "2026-01-02",
            "merchant_display_name": "Private merchant sentinel",
            "notes": "Private financial notes sentinel",
            "allocations": [
                {"category_id": setup.categories[actor][0], "amount": "12"}
            ],
            **changes,
        }
    )


def save(
    setup: AggregateSetup,
    *,
    desired: TransactionCreate | TransactionPatch | None = None,
    key: UUID | None = None,
    actor: str = "a",
    ledger_id: UUID | None = None,
) -> Any:
    service = services()
    support = import_module("transaction_api_support")
    access = setup.access(actor, ledger_id=ledger_id)
    with support.observe_mutation(setup.engine) as witness:
        witness.expect_identity(
            ledger_id=access.ledger_id,
            user_id=access.user_id,
            transaction_id=key,
            event_type="transaction.created"
            if key is None
            else ("transaction.voided" if desired is None else "transaction.updated"),
        )
        try:
            with Session(setup.engine) as session:
                if key is None:
                    result = service.create_transaction(
                        access=access,
                        session=session,
                        data=desired or data(setup, actor),
                    )
                elif desired is None:
                    result = service.void_transaction(
                        access=access, session=session, transaction_id=key
                    )
                else:
                    result = service.update_transaction(
                        access=access, session=session, transaction_id=key, data=desired
                    )
        finally:
            setup.ownership.reconcile(witness)
    return result


def parent(setup: AggregateSetup, key: UUID) -> Any:
    with setup.engine.connect() as connection:
        return (
            connection.execute(select(Transaction).where(Transaction.id == key))
            .mappings()
            .one()
        )


def children(setup: AggregateSetup, key: UUID) -> list[Any]:
    with setup.engine.connect() as connection:
        return list(
            connection.execute(
                select(TransactionAllocation)
                .where(TransactionAllocation.transaction_id == key)
                .order_by(TransactionAllocation.category_id)
            ).mappings()
        )


def audits(setup: AggregateSetup, key: UUID) -> list[Any]:
    with setup.engine.connect() as connection:
        return list(
            connection.execute(
                select(AuditEvent)
                .where(AuditEvent.resource_id == key)
                .order_by(AuditEvent.created_at, AuditEvent.id)
            ).mappings()
        )


@private_transaction_failures
def test_resource_transaction_contract(transaction_api_setup: AggregateSetup) -> None:
    setup = transaction_api_setup
    service = services()
    with Session(setup.engine) as session:
        with service._resource_transaction(session=session, mode="write") as connection:
            ensure(
                connection.exec_driver_sql(
                    "SELECT current_setting('transaction_isolation'), "
                    "current_setting('transaction_read_only'), "
                    "current_setting('TimeZone'), current_setting('lock_timeout'), "
                    "current_setting('statement_timeout')"
                ).one()
                == ("read committed", "off", "UTC", "5s", "10s")
            )
            ensure(
                connection.in_transaction() and not connection.in_nested_transaction()
            )
            driver = connection.connection.driver_connection
            ensure(
                not driver.autocommit
                and driver.info.transaction_status
                == psycopg.pq.TransactionStatus.INTRANS
            )
        ensure(not session.in_transaction())
    with setup.engine.connect() as observer:
        ensure(observer.scalar(text("SHOW lock_timeout")) == "0")
        ensure(observer.scalar(text("SHOW statement_timeout")) == "0")
    with Session(setup.engine) as session, session.begin():
        with pytest.raises(ValueError):
            with service._resource_transaction(session=session, mode="write"):
                ensure(False)
    with Session(setup.engine) as session:
        session.add(User(auth_subject="Private pending subject"))
        with pytest.raises(ValueError):
            with service._resource_transaction(session=session, mode="write"):
                ensure(False)
    with (
        setup.engine.connect() as connection,
        connection.begin(),
        Session(connection) as session,
    ):
        with pytest.raises(ValueError):
            with service._resource_transaction(session=session, mode="write"):
                ensure(False)


@private_transaction_failures
def test_autocommit_is_rejected_before_parent_insert(
    transaction_api_setup: AggregateSetup,
) -> None:
    setup = transaction_api_setup
    service = services()
    access, request = setup.access(), data(setup)
    before = snapshot_aggregate_database(setup.engine)
    engine = create_engine(setup.engine.url, isolation_level="AUTOCOMMIT")
    try:
        with Session(engine) as session, pytest.raises(ValueError):
            service.create_transaction(access=access, session=session, data=request)
    finally:
        engine.dispose()
    ensure(snapshot_aggregate_database(setup.engine) == before)


@pytest.mark.parametrize(
    "case",
    [
        "purchase",
        "income",
        "refund",
        "reimbursement",
        "transfer_in",
        "transfer_out",
        "adjustment_in",
        "adjustment_out",
        "zero",
    ],
)
@private_transaction_failures
def test_create_balanced_confirmed_manual_aggregate(
    transaction_api_setup: AggregateSetup, case: str
) -> None:
    setup = transaction_api_setup
    services()
    kind = case.split("_")[0] if case != "zero" else "purchase"
    direction = (
        "inflow"
        if case in {"income", "refund", "reimbursement", "transfer_in", "adjustment_in"}
        else "outflow"
    )
    extra: dict[str, Any] = {"amount": "0", "allocations": []} if case == "zero" else {}
    desired = data(
        setup,
        transaction_kind=kind,
        direction=direction,
        **extra,
    )
    result = save(setup, desired=desired)
    row = parent(setup, result.transaction_id)
    body = json.loads(result.body)
    ensure(
        row["ledger_id"] == setup.pair.a.ledger_id
        and row["created_by_user_id"] == setup.pair.a.user_id
        and row["status"] == "confirmed"
    )
    ensure(body["amount"] == ("0.0000" if case == "zero" else "12.0000"))
    events = audits(setup, result.transaction_id)
    ensure(
        len(events) == 1
        and events[0]["event_type"] == "transaction.created"
        and events[0]["user_id"] == setup.pair.a.user_id
        and events[0]["ledger_id"] == setup.pair.a.ledger_id
        and events[0]["resource_type"] == "transaction"
        and events[0]["metadata_json"] is None
    )
    with setup.engine.connect() as connection:
        ensure(
            connection.scalar(
                text("SELECT metadata_json IS NULL FROM audit_events WHERE id=:id"),
                {"id": events[0]["id"]},
            )
            is True
        )
    for child in children(setup, result.transaction_id):
        ensure(
            child["source"] == "user"
            and child["confidence"] is None
            and child["user_confirmed"] is True
        )


@pytest.mark.parametrize("case", ["parent", "allocation", "neither"])
@private_transaction_failures
def test_patch_audit_uses_actual_aggregate_change(
    transaction_api_setup: AggregateSetup, case: str
) -> None:
    setup = transaction_api_setup
    created = save(setup, desired=data(setup))
    key = created.transaction_id
    old, old_children, old_events = (
        parent(setup, key),
        children(setup, key),
        audits(setup, key),
    )
    changes: dict[str, Any]
    if case == "parent":
        changes = {"notes": "Private changed note"}
    elif case == "allocation":
        changes = {
            "allocations": [{"category_id": setup.categories["a"][1], "amount": "12"}]
        }
    else:
        changes = {
            "amount": "12.0000",
            "occurred_on": "2026-01-02",
            "merchant_display_name": "  Private merchant sentinel  ",
            "source_name": None,
            "payment_method_id": None,
            "notes": "Private financial notes sentinel",
            "allocations": [
                {"category_id": setup.categories["a"][0], "amount": "12.0000"}
            ],
        }
    save(setup, key=key, desired=TransactionPatch.model_validate(changes))
    fresh, new_children, new_events = (
        parent(setup, key),
        children(setup, key),
        audits(setup, key),
    )
    if case == "neither":
        ensure(
            fresh == old and new_children == old_children and new_events == old_events
        )
    else:
        ensure(
            fresh["updated_at"] > old["updated_at"]
            and len(new_events) == 2
            and new_events[0] == old_events[0]
            and new_events[1]["event_type"] == "transaction.updated"
        )
        if case == "allocation":
            ensure(
                {k: v for k, v in fresh.items() if k != "updated_at"}
                == {k: v for k, v in old.items() if k != "updated_at"}
            )
    stable = snapshot_aggregate_database(setup.engine)
    save(setup, key=key, desired=TransactionPatch.model_validate(changes))
    ensure(snapshot_aggregate_database(setup.engine) == stable)


@private_transaction_failures
def test_financial_change_requires_explicit_full_set_and_exact_total(
    transaction_api_setup: AggregateSetup,
) -> None:
    setup = transaction_api_setup
    key = save(setup).transaction_id
    for changes in (
        {"amount": "13"},
        {"currency": "EUR"},
        {"direction": "inflow", "transaction_kind": "income"},
    ):
        before = snapshot_aggregate_database(setup.engine)
        with pytest.raises(InvalidTransactionRequest):
            save(setup, key=key, desired=TransactionPatch.model_validate(changes))
        ensure(snapshot_aggregate_database(setup.engine) == before)
    with pytest.raises(AllocationTotalMismatch):
        save(
            setup,
            key=key,
            desired=TransactionPatch.model_validate(
                {
                    "amount": "13",
                    "allocations": [
                        {"category_id": setup.categories["a"][0], "amount": "12"}
                    ],
                }
            ),
        )
    save(
        setup,
        key=key,
        desired=TransactionPatch.model_validate({"amount": "0", "allocations": []}),
    )
    ensure(parent(setup, key)["amount"] == Decimal("0") and children(setup, key) == [])
    save(
        setup,
        key=key,
        desired=TransactionPatch.model_validate(
            {
                "amount": "13",
                "allocations": [
                    {"category_id": setup.categories["a"][0], "amount": "13"}
                ],
            }
        ),
    )
    ensure(
        parent(setup, key)["amount"] == Decimal("13")
        and children(setup, key)[0]["amount"] == Decimal("13")
    )


@private_transaction_failures
def test_legacy_omission_revalidates_and_explicit_replacement_repairs(
    transaction_api_setup: AggregateSetup,
) -> None:
    setup = transaction_api_setup
    services()
    key = setup.commit_parent("a", currency="ZZZ", notes="n" * 5000)
    before = snapshot_aggregate_database(setup.engine)
    with pytest.raises(TransactionStateConflict):
        save(
            setup,
            key=key,
            desired=TransactionPatch(notes="Private attempted correction"),
        )
    ensure(snapshot_aggregate_database(setup.engine) == before)
    save(
        setup,
        key=key,
        desired=TransactionPatch.model_validate(
            {"allocations": [{"category_id": setup.categories["a"][0], "amount": "12"}]}
        ),
    )
    ensure(
        parent(setup, key)["currency"] == "ZZZ"
        and parent(setup, key)["notes"] == "n" * 5000
    )


@private_transaction_failures
def test_payment_selection_retains_inactive_current_but_rejects_new(
    transaction_api_setup: AggregateSetup,
) -> None:
    setup = transaction_api_setup
    services()
    active = setup.payments.commit_method(
        ledger_id=setup.pair.a.ledger_id, type="card", last_four="7391"
    )
    inactive = setup.payments.commit_method(
        ledger_id=setup.pair.a.ledger_id, type="card", last_four="7391", active=False
    )
    foreign = setup.payments.commit_method(
        ledger_id=setup.pair.b.ledger_id, type="cash"
    )
    key = save(setup, desired=data(setup, payment_method_id=active)).transaction_id
    with setup.engine.begin() as connection:
        from app.models import PaymentMethod

        connection.execute(
            update(PaymentMethod).where(PaymentMethod.id == active).values(active=False)
        )
    save(
        setup, key=key, desired=TransactionPatch(notes="Private retained payment note")
    )
    save(setup, key=key, desired=TransactionPatch(payment_method_id=active))
    before = snapshot_aggregate_database(setup.engine)
    for method in (foreign, uuid4()):
        with pytest.raises(TransactionPaymentMethodNotFound):
            save(setup, key=key, desired=TransactionPatch(payment_method_id=method))
    with pytest.raises(TransactionPaymentMethodIneligible):
        save(setup, key=key, desired=TransactionPatch(payment_method_id=inactive))
    ensure(snapshot_aggregate_database(setup.engine) == before)
    save(setup, key=key, desired=TransactionPatch(payment_method_id=None))
    ensure(parent(setup, key)["payment_method_id"] is None)


@private_transaction_failures
def test_foreign_category_failure_rolls_back_actual_parent_owner(
    transaction_api_setup: AggregateSetup,
) -> None:
    setup = transaction_api_setup
    key = save(setup).transaction_id
    before = snapshot_aggregate_database(setup.engine)
    for category in (setup.categories["b"][0], uuid4()):
        with pytest.raises(AllocationCategoryNotFound):
            save(
                setup,
                key=key,
                desired=TransactionPatch.model_validate(
                    {
                        "notes": "Private pre-error changed note",
                        "allocations": [{"category_id": category, "amount": "12"}],
                    }
                ),
            )
        ensure(snapshot_aggregate_database(setup.engine) == before)


@pytest.mark.parametrize(
    "case", ["runtime", "constraint", "availability", "materialization"]
)
@pytest.mark.parametrize("operation", ["create", "patch", "void"])
@private_transaction_failures
def test_audit_or_materialization_failure_rolls_back_aggregate(
    transaction_api_setup: AggregateSetup,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    operation: str,
) -> None:
    setup = transaction_api_setup
    service = services()
    key = None if operation == "create" else save(setup).transaction_id
    before = snapshot_aggregate_database(setup.engine)
    observed = [False]
    original = service._insert_transaction_audit

    def fail_audit(**kwargs: Any) -> None:
        connection = kwargs["connection"]
        ensure(connection.in_transaction() and connection.scalar(text("SELECT 1")) == 1)
        observed[0] = True
        if case == "constraint":
            connection.execute(insert(AuditEvent).values(event_type=None))
        elif case == "availability":
            connection.exec_driver_sql("SET LOCAL statement_timeout='5ms'")
            connection.exec_driver_sql("SELECT pg_sleep(1)")
        else:
            original(**kwargs)
            raise RuntimeError("Synthetic audit failure")

    def fail_materialization(*args: Any, **kwargs: Any) -> Any:
        observed[0] = True
        raise ValueError("Synthetic serialization defect")

    monkeypatch.setattr(
        service,
        "_detail" if case == "materialization" else "_insert_transaction_audit",
        fail_materialization if case == "materialization" else fail_audit,
    )
    expected = (
        TransactionUnavailable
        if case == "availability"
        else (
            DBAPIError
            if case == "constraint"
            else (ValueError if case == "materialization" else RuntimeError)
        )
    )
    desired = (
        data(setup)
        if operation == "create"
        else (
            TransactionPatch(notes="Private failed note")
            if operation == "patch"
            else None
        )
    )
    with pytest.raises(expected) as caught:
        save(setup, key=key, desired=desired)
    if case == "constraint":
        ensure(
            getattr(getattr(caught.value, "orig", None), "sqlstate", None) == "23502"
        )
    ensure(observed[0] and snapshot_aggregate_database(setup.engine) == before)


@private_transaction_failures
def test_void_preserves_every_financial_field_and_is_idempotent(
    transaction_api_setup: AggregateSetup,
) -> None:
    setup = transaction_api_setup
    key = save(setup).transaction_id
    old, allocation = parent(setup, key), children(setup, key)
    save(setup, key=key)
    fresh = parent(setup, key)
    ensure(fresh["status"] == "voided" and fresh["updated_at"] > old["updated_at"])
    ensure(
        {k: v for k, v in fresh.items() if k not in {"status", "updated_at"}}
        == {k: v for k, v in old.items() if k not in {"status", "updated_at"}}
    )
    ensure(
        children(setup, key) == allocation
        and [row["event_type"] for row in audits(setup, key)]
        == ["transaction.created", "transaction.voided"]
    )
    stable = snapshot_aggregate_database(setup.engine)
    save(setup, key=key)
    with pytest.raises(TransactionVoided):
        save(setup, key=key, desired=TransactionPatch(notes="Private forbidden edit"))
    ensure(snapshot_aggregate_database(setup.engine) == stable)
    legacy = setup.commit_parent("b")
    save(setup, key=legacy, actor="b")
    ensure(
        parent(setup, legacy)["status"] == "voided" and children(setup, legacy) == []
    )


@private_transaction_failures
def test_audit_uses_acting_member(transaction_api_setup: AggregateSetup) -> None:
    setup = transaction_api_setup
    services()
    shared = setup.pair.shared_ledger_id
    assert shared is not None
    setup.scenario.commit_role_change(
        user_id=setup.pair.b.user_id, ledger_id=shared, role="editor"
    )
    key = save(setup, ledger_id=shared, desired=data(setup, "shared")).transaction_id
    old = audits(setup, key)
    save(
        setup,
        key=key,
        actor="b",
        ledger_id=shared,
        desired=TransactionPatch(notes="Private other-member edit"),
    )
    events = audits(setup, key)
    ensure(
        parent(setup, key)["created_by_user_id"] == setup.pair.a.user_id
        and events[0] == old[0]
        and events[1]["user_id"] == setup.pair.b.user_id
        and events[1]["ledger_id"] == shared
    )


@private_transaction_failures
def test_repeated_request_id_is_only_correlation(
    transaction_api_setup: AggregateSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = transaction_api_setup
    service = services()
    same = str(uuid4())
    monkeypatch.setattr(service, "_request_correlation_id", lambda: same)
    first, second = save(setup), save(setup)
    ensure(first.transaction_id != second.transaction_id)
    a, b = audits(setup, first.transaction_id), audits(setup, second.transaction_id)
    ensure(
        a[0]["request_id"] == b[0]["request_id"] == same and a[0]["id"] != b[0]["id"]
    )


@private_transaction_failures
def test_service_role_precedes_resource_checkout(
    transaction_api_setup: AggregateSetup,
) -> None:
    setup = transaction_api_setup
    service = services()
    shared = setup.pair.shared_ledger_id
    assert shared is not None
    access = setup.access("b", ledger_id=shared)
    checkouts = [0]

    def checkout(*args: Any) -> None:
        checkouts[0] += 1

    event.listen(setup.engine, "checkout", checkout)
    try:
        with Session(setup.engine) as session, pytest.raises(InsufficientLedgerRole):
            service.create_transaction(
                access=access, session=session, data=data(setup, "shared")
            )
        ensure(checkouts == [0])
    finally:
        event.remove(setup.engine, "checkout", checkout)


@private_transaction_failures
def test_no_result_or_visibility_before_real_dbapi_commit(
    transaction_api_setup: AggregateSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = transaction_api_setup
    services()
    old = snapshot_aggregate_database(setup.engine)
    entered, release = Event(), Event()
    original = setup.engine.dialect.do_commit
    commits = [0]

    def gated(driver: Any) -> None:
        # Authorization has its own earlier transaction. Gate/count the actual
        # resource operation, not the membership resolver's acknowledged commit.
        current = import_module("transaction_api_support")._operation.get()
        if current is None or current.outcome != "active":
            original(driver)
            return
        entered.set()
        if not release.wait(3):
            raise RuntimeError("Synthetic commit gate timed out")
        original(driver)
        commits[0] += 1

    monkeypatch.setattr(setup.engine.dialect, "do_commit", gated)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(save, setup)
        try:
            ensure(entered.wait(3) and not future.done() and commits[0] == 0)
            ensure(snapshot_aggregate_database(setup.engine) == old)
        finally:
            release.set()
        result = future.result(timeout=12)
    ensure(commits[0] == 1 and result.transaction_id in setup.ownership.parents)


@private_transaction_failures
def test_normalized_equal_patch_retains_model_provenance_and_inactive_history(
    transaction_api_setup: AggregateSetup,
) -> None:
    setup = transaction_api_setup
    method = setup.payments.commit_method(ledger_id=setup.pair.a.ledger_id, type="cash")
    key = save(
        setup,
        desired=data(
            setup,
            payment_method_id=method,
            occurred_at="2026-01-02T12:00:00Z",
            allocations=[
                {"category_id": setup.categories["a"][0], "amount": "7"},
                {"category_id": setup.categories["a"][1], "amount": "5"},
            ],
        ),
    ).transaction_id
    with setup.engine.begin() as connection:
        connection.execute(
            update(TransactionAllocation)
            .where(TransactionAllocation.transaction_id == key)
            .values(source="model", confidence=Decimal("0.7500"), user_confirmed=False)
        )
        connection.execute(
            update(Category)
            .where(Category.id.in_(setup.categories["a"][:2]))
            .values(is_active=False)
        )
        connection.execute(
            update(PaymentMethod).where(PaymentMethod.id == method).values(active=False)
        )
    before = snapshot_aggregate_database(setup.engine)
    patch = TransactionPatch.model_validate(
        {
            "amount": "12.0000",
            "occurred_at": "2026-01-02T07:00:00-05:00",
            "payment_method_id": str(method).upper(),
            "merchant_display_name": "  Private merchant sentinel  ",
            "allocations": [
                {"category_id": setup.categories["a"][1], "amount": "5.0000"},
                {"category_id": setup.categories["a"][0], "amount": "7.0000"},
            ],
        }
    )
    save(setup, key=key, desired=patch)
    save(
        setup,
        key=key,
        desired=TransactionPatch(notes="Private financial notes sentinel"),
    )
    ensure(snapshot_aggregate_database(setup.engine) == before)


@pytest.mark.parametrize("case", ["unbalanced", "wrong_scope", "fallback"])
@private_transaction_failures
def test_invalid_omitted_stored_set_fails_after_complete_rollback(
    transaction_api_setup: AggregateSetup,
    case: str,
) -> None:
    setup = transaction_api_setup
    category = setup.categories["a"][3 if case == "fallback" else 0]
    key = save(
        setup,
        desired=data(setup, allocations=[{"category_id": category, "amount": "12"}]),
    ).transaction_id
    with setup.engine.begin() as connection:
        if case == "unbalanced":
            connection.execute(
                update(TransactionAllocation)
                .where(TransactionAllocation.transaction_id == key)
                .values(amount=Decimal("11"))
            )
        else:
            changes: dict[str, Any] = (
                {"direction_scope": "inflow"}
                if case == "wrong_scope"
                else {"is_active": False}
            )
            connection.execute(
                update(Category).where(Category.id == category).values(**changes)
            )
    before = snapshot_aggregate_database(setup.engine)
    with pytest.raises(TransactionStateConflict):
        save(
            setup,
            key=key,
            desired=TransactionPatch(notes="Private attempted legacy edit"),
        )
    ensure(snapshot_aggregate_database(setup.engine) == before)
    save(
        setup,
        key=key,
        desired=TransactionPatch.model_validate(
            {"allocations": [{"category_id": setup.categories["a"][1], "amount": "12"}]}
        ),
    )
    ensure(
        len(children(setup, key)) == 1
        and children(setup, key)[0]["category_id"] == setup.categories["a"][1]
    )


@pytest.mark.parametrize("phase", ["before_commit", "lost_ack"])
@private_transaction_failures
def test_uncertain_commit_grants_no_creation_ownership(
    transaction_api_setup: AggregateSetup,
    phase: str,
) -> None:
    template = transaction_api_setup
    service = services()
    support = import_module("transaction_api_support")
    with owned_database(template.engine) as engine:
        command.upgrade(migration_config(engine), "head")
        scenario = TenantScenario(engine)
        try:
            pair = scenario.commit_pair()
            with engine.begin() as connection:
                category = scenario.insert_category(
                    connection,
                    ledger_id=pair.a.ledger_id,
                    name="Private uncertain category",
                    direction_scope="both",
                )
            owner = support.AggregateOwnership(scenario)
            setup = replace(
                template,
                scenario=scenario,
                pair=pair,
                ownership=owner,
                payments=Methods(scenario),
                categories={"a": (category,)},
            )
            access, request = setup.access(), data(setup)
            before = snapshot_aggregate_database(engine)
            original = engine.dialect.do_commit

            def fail_commit(driver: Any) -> None:
                if phase == "lost_ack":
                    original(driver)
                raise RuntimeError("Synthetic acknowledgement failure")

            with pytest.MonkeyPatch.context() as patch:
                patch.setattr(engine.dialect, "do_commit", fail_commit)
                with support.observe_mutation(engine) as witness:
                    witness.expect_identity(
                        ledger_id=access.ledger_id,
                        user_id=access.user_id,
                        event_type="transaction.created",
                    )
                    with Session(engine) as session, pytest.raises(RuntimeError):
                        service.create_transaction(
                            access=access, session=session, data=request
                        )
                    ensure(witness.outcome == "uncertain")
                    with pytest.raises(ValueError):
                        owner.reconcile(witness)
            ensure(not owner.parents and not owner.allocations and not owner.audits)
            after = snapshot_aggregate_database(engine)
            if phase == "before_commit":
                ensure(after == before)
            else:
                ensure(
                    after.rows[:5] == before.rows[:5]
                    and all(len(rows) == 1 for rows in after.rows[5:])
                )
                with pytest.raises(ValueError):
                    owner.cleanup()
                ensure(snapshot_aggregate_database(engine) == after)
        finally:
            # Unknown commit rows are never adopted or deleted by a scenario.
            # This entire database is a guarded, operation-owned disposable target.
            scenario._close()


@private_transaction_failures
def test_omitted_legacy_set_over_wire_limit_is_revalidated_not_truncated(
    transaction_api_setup: AggregateSetup,
) -> None:
    setup = transaction_api_setup
    key = setup.commit_parent(amount=Decimal("101"))
    inserted = set()
    with setup.engine.begin() as connection:
        for index in range(101):
            category = setup.scenario.insert_category(
                connection,
                ledger_id=setup.pair.a.ledger_id,
                name=f"Private legacy category {index}",
                direction_scope="both",
            )
            child = uuid4()
            connection.execute(
                insert(TransactionAllocation).values(
                    id=child,
                    ledger_id=setup.pair.a.ledger_id,
                    transaction_id=key,
                    category_id=category,
                    amount=Decimal("1"),
                    source="model",
                    confidence=None,
                    user_confirmed=False,
                )
            )
            inserted.add(child)
    setup.ownership.allocations.update(inserted)
    before_children = children(setup, key)
    save(setup, key=key, desired=TransactionPatch(notes="Private valid legacy edit"))
    ensure(children(setup, key) == before_children and len(before_children) == 101)


@pytest.mark.parametrize("operation", ["patch", "void"])
@private_transaction_failures
def test_missing_and_foreign_parent_have_no_mutation(
    transaction_api_setup: AggregateSetup,
    operation: str,
) -> None:
    setup = transaction_api_setup
    foreign = save(setup, actor="b").transaction_id
    before = snapshot_aggregate_database(setup.engine)
    for key in (foreign, uuid4()):
        with pytest.raises(TransactionNotFound):
            save(
                setup,
                key=key,
                desired=TransactionPatch(notes="Private forbidden edit")
                if operation == "patch"
                else None,
            )
        ensure(snapshot_aggregate_database(setup.engine) == before)


@pytest.mark.parametrize("phase", ["pool", "acquisition", "operation", "programming"])
@private_transaction_failures
def test_write_availability_classification_is_narrow(
    transaction_api_setup: AggregateSetup,
    monkeypatch: pytest.MonkeyPatch,
    phase: str,
) -> None:
    setup = transaction_api_setup
    service = services()
    access, request = setup.access(), data(setup)
    before = snapshot_aggregate_database(setup.engine)
    if phase == "pool":
        error: Exception = TimeoutError("Synthetic private pool failure")
    elif phase == "programming":
        error = ProgrammingError(
            None, None, psycopg.ProgrammingError("Synthetic private defect")
        )
    else:
        error = OperationalError(
            None,
            None,
            psycopg.OperationalError("Synthetic private acquisition failure"),
        )

    def fail(*args: Any, **kwargs: Any) -> Any:
        raise error

    with monkeypatch.context() as patch:
        patch.setattr(
            Session
            if phase in {"pool", "acquisition"}
            else import_module("sqlalchemy").Connection,
            "connection" if phase in {"pool", "acquisition"} else "execute",
            fail,
        )
        with (
            Session(setup.engine) as session,
            pytest.raises(
                TransactionUnavailable
                if phase in {"pool", "acquisition"}
                else type(error)
            ),
        ):
            service.create_transaction(access=access, session=session, data=request)
    ensure(snapshot_aggregate_database(setup.engine) == before)


@private_transaction_failures
def test_unvalidated_create_is_rejected_before_checkout(
    transaction_api_setup: AggregateSetup,
) -> None:
    setup = transaction_api_setup
    service = services()
    access = setup.access()
    before = snapshot_aggregate_database(setup.engine)
    bad = TransactionCreate.model_construct(amount="NaN")
    with Session(setup.engine) as session, pytest.raises(InvalidTransactionRequest):
        service.create_transaction(access=access, session=session, data=bad)
    ensure(snapshot_aggregate_database(setup.engine) == before)


@private_transaction_failures
def test_failed_session_is_rejected_without_repair(
    transaction_api_setup: AggregateSetup,
) -> None:
    setup = transaction_api_setup
    service = services()
    before = snapshot_aggregate_database(setup.engine)
    with Session(setup.engine) as session:
        session.add(User(auth_subject=None))
        with pytest.raises(DBAPIError):
            session.flush()
        ensure(not session.is_active)
        with pytest.raises(ValueError):
            with service._resource_transaction(session=session, mode="write"):
                ensure(False)
        ensure(not session.is_active)
        session.rollback()
    ensure(snapshot_aggregate_database(setup.engine) == before)


@private_transaction_failures
def test_resource_locks_parent_then_payment_then_ordered_categories(
    transaction_api_setup: AggregateSetup,
) -> None:
    setup = transaction_api_setup
    method = setup.payments.commit_method(ledger_id=setup.pair.a.ledger_id, type="cash")
    observed: list[tuple[str, UUID | None]] = []

    def selected(
        connection: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if "FOR UPDATE OF transactions" in statement:
            observed.append(("parent", None))
        elif "FOR SHARE OF payment_methods" in statement:
            observed.append(("payment", None))
        elif "FOR SHARE OF categories" in statement:
            observed.append(("category", parameters["id_1"]))

    event.listen(setup.engine, "after_cursor_execute", selected)
    try:
        save(
            setup,
            desired=data(
                setup,
                payment_method_id=method,
                allocations=[
                    {"category_id": key, "amount": "6"}
                    for key in sorted(setup.categories["a"][:2], reverse=True)
                ],
            ),
        )
    finally:
        event.remove(setup.engine, "after_cursor_execute", selected)
    ensure(observed[:2] == [("parent", None), ("payment", None)])
    category_start = next(
        index for index, value in enumerate(observed) if value[0] == "category"
    )
    ensure(all(value[0] == "parent" for value in observed[2:category_start]))
    ensure(
        observed[category_start:]
        == [("category", key) for key in sorted(setup.categories["a"][:2])]
    )

from concurrent.futures import Future, ThreadPoolExecutor
from contextvars import ContextVar
from decimal import Decimal
from importlib import import_module
from threading import Barrier, Event
from time import monotonic
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, event, select, text, update
from tenant_support import auth_headers
from test_transaction_api_http import boundary, call, create, resource_engine
from test_transaction_api_isolation_postgres import created
from test_transaction_api_writes_postgres import (
    audits,
    children,
    data,
    parent,
    services,
)
from transaction_api_support import (
    AggregateSetup,
    CreationWitness,
    snapshot_aggregate_database,
)
from transaction_support import (
    PrivateTransactionFailure,
    ensure,
    private_transaction_failures,
)

from app.http import responses as http_responses
from app.merchants.service import get_or_create_merchant_for_ledger
from app.models import Category, PaymentMethod, TransactionAllocation

pytest_plugins = ["transaction_support", "transaction_api_support"]


@pytest.mark.parametrize("case", ["foreign_id", "malformed", "lost"])
@private_transaction_failures
def test_defective_receipt_cannot_redirect_exact_committed_ownership(
    transaction_api_setup: AggregateSetup,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    setup = transaction_api_setup
    foreign = created(setup, "b")
    known = set(setup.ownership.parents)
    boundary()
    original = getattr(http_responses, "Response")

    def response(body: bytes, **kwargs: Any) -> Any:
        if kwargs.get("status_code") == 201:
            if case == "lost":
                raise RuntimeError("Synthetic private lost response")
            if case == "malformed":
                body = b"invalid JSON"
            else:
                import json

                payload = json.loads(body)
                payload["id"] = str(foreign)
                body = json.dumps(payload).encode()
        return original(body, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(http_responses, "Response", response)
        with pytest.raises(PrivateTransactionFailure):
            create(setup)
    inserted = setup.ownership.parents - known
    ensure(len(inserted) == 1 and foreign not in inserted)
    key = next(iter(inserted))
    ensure(parent(setup, key)["ledger_id"] == setup.pair.a.ledger_id)
    ensure(
        len(audits(setup, key)) == 1
        and audits(setup, key)[0]["id"] in setup.ownership.audits
    )
    before = snapshot_aggregate_database(setup.engine)
    ensure(parent(setup, foreign)["ledger_id"] == setup.pair.b.ledger_id)
    ensure(snapshot_aggregate_database(setup.engine) == before)


_phase: ContextVar[str] = ContextVar(
    "transaction_api_concurrency_phase", default="other"
)


def blocked(engine: Engine, waiter: int, holder: int, future: Future[Any]) -> bool:
    deadline = monotonic() + 3
    with engine.connect() as observer:
        while monotonic() < deadline:
            if holder in observer.scalar(
                text("SELECT pg_blocking_pids(:pid)"), {"pid": waiter}
            ):
                return True
            if future.done():
                return False
    return False


def operation(
    setup: AggregateSetup,
    phase: str,
    witnesses: list[CreationWitness],
    method: str,
    **kwargs: Any,
) -> Any:
    token = _phase.set(phase)
    try:
        return call(setup, method, witnesses=witnesses, **kwargs)
    finally:
        _phase.reset(token)


@private_transaction_failures
def test_batch_cannot_explain_missing_child_without_acknowledged_delete(
    transaction_api_setup: AggregateSetup,
) -> None:
    setup = transaction_api_setup
    key = create(setup)
    witnesses: list[CreationWitness] = []
    for index in (1, 0):
        ensure(
            operation(
                setup,
                "writer",
                witnesses,
                "PATCH",
                key=key,
                json={
                    "allocations": [
                        {
                            "category_id": str(setup.categories["a"][index]),
                            "amount": "12",
                        }
                    ]
                },
            ).status_code
            == 200
        )
    saved = set(witnesses[1].removed_allocations)
    witnesses[1].removed_allocations.clear()
    old = (
        set(setup.ownership.parents),
        set(setup.ownership.allocations),
        set(setup.ownership.audits),
    )
    try:
        with pytest.raises(ValueError):
            setup.ownership.reconcile_batch(tuple(witnesses))
        ensure(
            old
            == (
                setup.ownership.parents,
                setup.ownership.allocations,
                setup.ownership.audits,
            )
        )
    finally:
        witnesses[1].removed_allocations.update(saved)
        setup.ownership.reconcile_batch(tuple(witnesses))


@private_transaction_failures
def test_provisional_insert_witness_has_no_precommit_cleanup_rights(
    transaction_api_setup: AggregateSetup,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    setup = transaction_api_setup
    support, service = import_module("transaction_api_support"), services()
    ready, release = Event(), Event()
    pending: list[CreationWitness] = []
    completed: list[CreationWitness] = []
    original = service._insert_transaction_audit

    def audit(**kwargs: Any) -> None:
        original(**kwargs)
        pending.append(support._operation.get())
        ready.set()
        if not release.wait(5):
            raise RuntimeError("Synthetic provisional gate timed out")

    monkeypatch.setattr(service, "_insert_transaction_audit", audit)
    before = snapshot_aggregate_database(setup.engine)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(
            operation,
            setup,
            "writer",
            completed,
            "POST",
            json=data(setup).model_dump(mode="json"),
        )
        try:
            ensure(
                ready.wait(3) and len(pending) == 1 and pending[0].outcome == "active"
            )
            with pytest.raises(ValueError):
                setup.ownership.reconcile(pending[0])
            ensure(
                not setup.ownership.parents
                and not setup.ownership.allocations
                and not setup.ownership.audits
            )
            ensure(snapshot_aggregate_database(setup.engine) == before)
        finally:
            release.set()
        ensure(future.result(timeout=12).status_code == 201)
    setup.ownership.reconcile_batch(tuple(completed))
    ensure(
        len(setup.ownership.parents)
        == len(setup.ownership.allocations)
        == len(setup.ownership.audits)
        == 1
    )


@private_transaction_failures
def test_completed_mutation_batch_has_exact_observer_reconciliation(
    transaction_api_setup: AggregateSetup,
) -> None:
    setup = transaction_api_setup
    ensure(hasattr(setup.ownership, "reconcile_batch"))
    key = create(setup)
    witnesses: list[CreationWitness] = []
    first = operation(
        setup,
        "first",
        witnesses,
        "PATCH",
        key=key,
        json={
            "allocations": [
                {"category_id": str(setup.categories["a"][1]), "amount": "12"}
            ]
        },
    )
    second = operation(
        setup,
        "second",
        witnesses,
        "PATCH",
        key=key,
        json={
            "allocations": [
                {"category_id": str(setup.categories["a"][0]), "amount": "12"}
            ]
        },
    )
    setup.ownership.reconcile_batch(tuple(witnesses))
    ensure(first.status_code == second.status_code == 200 and len(witnesses) == 2)
    ensure(all(witness.outcome == "committed" for witness in witnesses))
    ensure(
        {row["id"] for row in children(setup, key)}.issubset(
            setup.ownership.allocations
        )
    )
    ensure({row["id"] for row in audits(setup, key)}.issubset(setup.ownership.audits))


@pytest.mark.parametrize(
    "case",
    ["same_field", "disjoint", "full_set", "patch_void", "void_patch", "two_voids"],
)
@private_transaction_failures
def test_http_parent_lock_serializes_whole_aggregate(
    transaction_api_setup: AggregateSetup, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    setup = transaction_api_setup
    ensure(hasattr(setup.ownership, "reconcile_batch"))
    service = services()
    key = create(setup)
    unrelated = create(setup)
    witnesses: list[CreationWitness] = []
    locked, release, waiting = Event(), Event(), Event()
    pids: dict[str, int] = {}
    original = service._target

    def target(**kwargs: Any) -> Any:
        phase = _phase.get()
        if (
            kwargs["lock"]
            and kwargs["transaction_id"] == key
            and phase in {"first", "second"}
        ):
            pids[phase] = kwargs["connection"].scalar(text("SELECT pg_backend_pid()"))
            if phase == "second":
                waiting.set()
            row = original(**kwargs)
            if phase == "first":
                locked.set()
                if not release.wait(5):
                    raise RuntimeError("Synthetic parent gate timed out")
            return row
        return original(**kwargs)

    first_json: dict[str, Any] = {"notes": "Private first concurrent note"}
    second_json: dict[str, Any] = {"notes": "Private second concurrent note"}
    if case == "disjoint":
        second_json = {"source_name": "Private concurrent source"}
    if case == "full_set":
        first_json = {
            "allocations": [
                {"category_id": str(setup.categories["a"][1]), "amount": "12"}
            ]
        }
        second_json = {
            "allocations": [
                {"category_id": str(setup.categories["a"][0]), "amount": "12"}
            ]
        }
    first_void, second_void = (
        case in {"void_patch", "two_voids"},
        case in {"patch_void", "two_voids"},
    )
    monkeypatch.setattr(service, "_target", target)
    futures: list[Future[Any]] = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        try:
            first = pool.submit(
                operation,
                setup,
                "first",
                witnesses,
                "POST" if first_void else "PATCH",
                key=key,
                void=first_void,
                **({} if first_void else {"json": first_json}),
            )
            futures.append(first)
            ensure(locked.wait(3))
            old = snapshot_aggregate_database(setup.engine)
            second = pool.submit(
                operation,
                setup,
                "second",
                witnesses,
                "POST" if second_void else "PATCH",
                key=key,
                void=second_void,
                **({} if second_void else {"json": second_json}),
            )
            futures.append(second)
            ensure(
                waiting.wait(3)
                and blocked(setup.engine, pids["second"], pids["first"], second)
            )
            ensure(snapshot_aggregate_database(setup.engine) == old)
            ensure(
                call(
                    setup,
                    "PATCH",
                    key=unrelated,
                    json={"notes": "Private unrelated progress"},
                ).status_code
                == 200
            )
            created(setup, "b")
        finally:
            release.set()
            responses = [future.result(timeout=12) for future in futures]
    setup.ownership.reconcile_batch(tuple(witnesses))
    ensure(
        [response.status_code for response in responses]
        == [200, 409 if case == "void_patch" else 200]
    )
    row, events = parent(setup, key), audits(setup, key)
    if case == "same_field":
        ensure(row["notes"] == "Private second concurrent note")
    elif case == "disjoint":
        ensure(
            row["notes"] == "Private first concurrent note"
            and row["source_name"] == "Private concurrent source"
        )
    elif case == "full_set":
        ensure(
            len(children(setup, key)) == 1
            and children(setup, key)[0]["category_id"] == setup.categories["a"][0]
        )
    else:
        ensure(
            row["status"] == "voided"
            and sum(event["event_type"] == "transaction.voided" for event in events)
            == 1
        )
        if case == "patch_void":
            ensure(row["notes"] == "Private first concurrent note")
    ensure(len(events) == (2 if case in {"void_patch", "two_voids"} else 3))


@pytest.mark.parametrize(
    "case",
    [
        "reject_amount",
        "reject_direction",
        "reject_currency",
        "noop_amount",
        "noop_direction",
        "noop_currency",
        "noop_metadata_allocations",
    ],
)
@private_transaction_failures
def test_waiting_patch_uses_current_locked_state(
    transaction_api_setup: AggregateSetup, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    setup = transaction_api_setup
    allocations = [{"category_id": str(setup.categories["a"][0]), "amount": "12"}]
    if case == "noop_metadata_allocations":
        allocations = [
            {"category_id": str(setup.categories["a"][0]), "amount": "7"},
            {"category_id": str(setup.categories["a"][1]), "amount": "5"},
        ]
    key = create(setup, transaction_kind="adjustment", allocations=allocations)
    with setup.engine.begin() as connection:
        connection.execute(
            update(TransactionAllocation)
            .where(TransactionAllocation.transaction_id == key)
            .values(source="model", confidence=Decimal("0.7500"), user_confirmed=False)
        )
    initial_children = children(setup, key)
    field = case.split("_", 1)[1]
    old_values = {"amount": "12", "direction": "outflow", "currency": "USD"}
    new_values = {"amount": "24", "direction": "inflow", "currency": "EUR"}
    if field == "metadata_allocations":
        first_json: dict[str, Any] = {
            "notes": "Private serialized note",
            "allocations": list(reversed(allocations)),
        }
        second_json = {
            "notes": "  Private serialized note  ",
            "allocations": allocations,
        }
    else:
        first_json = {
            field: new_values[field],
            "allocations": [
                {
                    "category_id": str(setup.categories["a"][0]),
                    "amount": "24" if field == "amount" else "12",
                }
            ],
        }
        second_json = {
            field: old_values[field]
            if case.startswith("reject_")
            else new_values[field]
        }
    locked, release_first, waiting, acquired, release_second = (
        Event(),
        Event(),
        Event(),
        Event(),
        Event(),
    )
    service = services()
    original = service._target
    pids: dict[str, int] = {}
    witnesses: list[CreationWitness] = []
    second_dml = 0

    def target(**kwargs: Any) -> Any:
        phase = _phase.get()
        if not kwargs["lock"] or kwargs["transaction_id"] != key:
            return original(**kwargs)
        pids[phase] = kwargs["connection"].scalar(text("SELECT pg_backend_pid()"))
        if phase == "second":
            waiting.set()
        row = original(**kwargs)
        if phase == "first":
            locked.set()
            ensure(release_first.wait(5))
        elif phase == "second":
            acquired.set()
            ensure(release_second.wait(5))
        return row

    def executed(
        connection: Any,
        cursor: Any,
        statement: Any,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        nonlocal second_dml
        if _phase.get() == "second" and (
            context.isinsert or context.isupdate or context.isdelete
        ):
            second_dml += 1

    monkeypatch.setattr(service, "_target", target)
    engine = resource_engine(setup)
    futures: list[Future[Any]] = []
    event.listen(engine, "before_cursor_execute", executed)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            try:
                first = pool.submit(
                    operation,
                    setup,
                    "first",
                    witnesses,
                    "PATCH",
                    key=key,
                    json=first_json,
                )
                futures.append(first)
                ensure(locked.wait(3))
                before_first = snapshot_aggregate_database(setup.engine)
                second = pool.submit(
                    operation,
                    setup,
                    "second",
                    witnesses,
                    "PATCH",
                    key=key,
                    json=second_json,
                )
                futures.append(second)
                ensure(
                    waiting.wait(3)
                    and blocked(setup.engine, pids["second"], pids["first"], second)
                )
                ensure(snapshot_aggregate_database(setup.engine) == before_first)
                release_first.set()
                ensure(first.result(timeout=12).status_code == 200)
                ensure(acquired.wait(3))
                # The first commit is visible independently while the waiter
                # holds its actual parent lock, before evaluating that row.
                before_second = snapshot_aggregate_database(setup.engine)
                saved_parent = parent(setup, key)
                saved_children = children(setup, key)
                saved_audits = audits(setup, key)
                ensure(len(saved_audits) == 2)
                ensure(saved_audits[-1]["event_type"] == "transaction.updated")
                if field != "amount":
                    ensure(saved_children == initial_children)
            finally:
                release_first.set()
                release_second.set()
                responses = [future.result(timeout=12) for future in futures]
    finally:
        event.remove(engine, "before_cursor_execute", executed)
        setup.ownership.reconcile_batch(tuple(witnesses))
    expected_status = 422 if case.startswith("reject_") else 200
    ensure(responses[0].status_code == 200)
    ensure(responses[1].status_code == expected_status)
    ensure(second_dml == 0)
    ensure(snapshot_aggregate_database(setup.engine) == before_second)
    ensure(parent(setup, key) == saved_parent)
    ensure(children(setup, key) == saved_children)
    ensure(audits(setup, key) == saved_audits)
    if case.startswith("reject_"):
        ensure(
            responses[1].json()
            == {
                "error": {
                    "code": "validation_error",
                    "message": "Invalid transaction request.",
                    "details": {},
                }
            }
        )
    else:
        ensure(responses[1].json() == responses[0].json())


@private_transaction_failures
def test_simultaneous_identical_posts_have_distinct_marker_and_key_ownership(
    transaction_api_setup: AggregateSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = transaction_api_setup
    # First-merchant insertion serializes; these barriers test transaction witnesses.
    with setup.engine.begin() as connection:
        get_or_create_merchant_for_ledger(
            connection=connection,
            ledger_id=setup.pair.a.ledger_id,
            display_name=data(setup).merchant_display_name,
        )
    ensure(hasattr(setup.ownership, "reconcile_batch"))
    service = services()
    gate = Barrier(2, timeout=5)
    witnesses: list[CreationWitness] = []
    correlation = str(uuid4())
    original = service._insert_transaction_audit

    def audit(**kwargs: Any) -> None:
        original(**kwargs)
        gate.wait()

    monkeypatch.setattr(service, "_insert_transaction_audit", audit)
    monkeypatch.setattr(service, "_request_correlation_id", lambda: correlation)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(
                operation,
                setup,
                phase,
                witnesses,
                "POST",
                json=data(setup).model_dump(mode="json"),
            )
            for phase in ("first", "second")
        ]
        responses = [future.result(timeout=12) for future in futures]
    setup.ownership.reconcile_batch(tuple(witnesses))
    ensure(len(witnesses) == 2 and witnesses[0] is not witnesses[1])
    ensure(all(response.status_code == 201 for response in responses))
    ensure(
        all(
            witness.outcome == "committed" and witness.commits == 1
            for witness in witnesses
        )
    )
    ensure(
        all(
            not (getattr(witnesses[0], field) & getattr(witnesses[1], field))
            for field in ("parents", "allocations", "audits")
        )
    )
    keys = [UUID(response.json()["id"]) for response in responses]
    ensure(len(set(keys)) == 2 and set(keys) == setup.ownership.parents)
    ensure(all(audits(setup, key)[0]["request_id"] == correlation for key in keys))


@private_transaction_failures
def test_witness_registration_cannot_mutate_an_inflight_listener_dispatch(
    transaction_api_setup: AggregateSetup,
) -> None:
    setup = transaction_api_setup
    with setup.engine.begin() as connection:
        get_or_create_merchant_for_ledger(
            connection=connection,
            ledger_id=setup.pair.a.ledger_id,
            display_name=data(setup).merchant_display_name,
        )
    support = import_module("transaction_api_support")
    engine = resource_engine(setup)
    paused, release = Event(), Event()
    witnesses: list[CreationWitness] = []

    def gate(
        connection: Any,
        cursor: Any,
        statement: Any,
        parameters: Any,
        context: Any,
        many: bool,
    ) -> None:
        table = getattr(
            getattr(getattr(context.compiled, "statement", None), "table", None),
            "name",
            None,
        )
        if _phase.get() == "first" and context.isinsert and table == "transactions":
            paused.set()
            if not release.wait(5):
                raise RuntimeError("Synthetic witness-dispatch gate timed out")

    event.listen(engine, "after_cursor_execute", gate)
    try:
        with (
            support.observe_mutation(engine),
            ThreadPoolExecutor(max_workers=2) as pool,
        ):
            first = pool.submit(
                operation,
                setup,
                "first",
                witnesses,
                "POST",
                json=data(setup).model_dump(mode="json"),
            )
            try:
                ensure(paused.wait(3))
                second = pool.submit(
                    operation,
                    setup,
                    "second",
                    witnesses,
                    "POST",
                    json=data(setup).model_dump(mode="json"),
                )
                response = second.result(timeout=12)
            finally:
                release.set()
                result = first.result(timeout=12)
            setup.ownership.reconcile_batch(tuple(witnesses))
            ensure(
                response.status_code == result.status_code == 201
                and len(setup.ownership.parents) == 2
            )
    finally:
        event.remove(engine, "after_cursor_execute", gate)


@pytest.mark.parametrize("resource", ["payment", "category"])
@pytest.mark.parametrize("order", ["selection_first", "deactivation_first"])
@private_transaction_failures
def test_http_selection_and_real_deactivation_serialize_before_fk_assignment(
    transaction_api_setup: AggregateSetup,
    monkeypatch: pytest.MonkeyPatch,
    resource: str,
    order: str,
) -> None:
    setup = transaction_api_setup
    service = services()
    support = import_module("transaction_api_support")
    engine = resource_engine(setup)
    model = PaymentMethod if resource == "payment" else Category
    candidate = (
        setup.payments.commit_method(ledger_id=setup.pair.a.ledger_id, type="cash")
        if resource == "payment"
        else setup.categories["a"][0]
    )
    url = (
        f"/api/v1/ledgers/{setup.pair.a.ledger_id}/"
        + ("payment-methods" if resource == "payment" else "categories")
        + f"/{candidate}"
    )
    selected, deactivating, release = Event(), Event(), Event()
    pids: dict[str, int] = {}
    witnesses: list[CreationWitness] = []
    before = snapshot_aggregate_database(setup.engine)

    def observe(
        connection: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        many: bool,
    ) -> None:
        phase = _phase.get()
        if (
            phase == "selection"
            and f"FROM {model.__tablename__}" in statement
            and "FOR SHARE" in statement
        ):
            pids[phase] = connection.scalar(text("SELECT pg_backend_pid()"))
            if order == "deactivation_first":
                selected.set()
        if phase == "deactivation":
            if (
                order == "selection_first"
                and f"FROM {model.__tablename__}" in statement
                and "FOR UPDATE" in statement
            ):
                pids[phase] = connection.scalar(text("SELECT pg_backend_pid()"))
                deactivating.set()

    def after(
        connection: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        many: bool,
    ) -> None:
        if (
            _phase.get() == "deactivation"
            and order == "deactivation_first"
            and statement.startswith("UPDATE " + model.__tablename__)
        ):
            pids["deactivation"] = connection.scalar(text("SELECT pg_backend_pid()"))
            deactivating.set()
            if not release.wait(5):
                raise RuntimeError("Synthetic deactivation gate timed out")

    if resource == "payment":
        original = service._payment

        def payment(**kwargs: Any) -> None:
            original(**kwargs)
            if _phase.get() == "selection" and order == "selection_first":
                selected.set()
                if not release.wait(5):
                    raise RuntimeError("Synthetic payment SHARE gate timed out")

        monkeypatch.setattr(service, "_payment", payment)
    else:
        primitive = import_module("app.transactions.allocations")
        original_category = primitive._check_category

        def category(*args: Any, **kwargs: Any) -> None:
            original_category(*args, **kwargs)
            if _phase.get() == "selection" and order == "selection_first":
                selected.set()
                if not release.wait(5):
                    raise RuntimeError("Synthetic category SHARE gate timed out")

        monkeypatch.setattr(primitive, "_check_category", category)

    def deactivate() -> Any:
        token = _phase.set("deactivation")
        try:
            return setup.client.delete(
                url, headers=auth_headers(setup.token_for(subject=setup.pair.a.subject))
            )
        finally:
            _phase.reset(token)

    extra: dict[str, Any] = (
        {"payment_method_id": candidate} if resource == "payment" else {}
    )
    desired = data(setup, **extra).model_dump(mode="json")
    event.listen(engine, "before_cursor_execute", observe)
    event.listen(engine, "after_cursor_execute", after)
    futures: list[Future[Any]] = []
    try:
        with (
            support.observe_mutation(engine),
            ThreadPoolExecutor(max_workers=2) as pool,
        ):
            try:
                if order == "selection_first":
                    selection = pool.submit(
                        operation, setup, "selection", witnesses, "POST", json=desired
                    )
                    futures.append(selection)
                    ensure(selected.wait(3))
                    deletion = pool.submit(deactivate)
                    futures.append(deletion)
                    ensure(
                        deactivating.wait(3)
                        and blocked(
                            setup.engine,
                            pids["deactivation"],
                            pids["selection"],
                            deletion,
                        )
                    )
                else:
                    deletion = pool.submit(deactivate)
                    futures.append(deletion)
                    ensure(deactivating.wait(3))
                    selection = pool.submit(
                        operation, setup, "selection", witnesses, "POST", json=desired
                    )
                    futures.append(selection)
                    ensure(
                        selected.wait(3)
                        and blocked(
                            setup.engine,
                            pids["selection"],
                            pids["deactivation"],
                            selection,
                        )
                    )
                ensure(snapshot_aggregate_database(setup.engine) == before)
            finally:
                release.set()
                for future in futures:
                    future.result(timeout=12)
            setup.ownership.reconcile_batch(tuple(witnesses))
            ensure(deletion.result().status_code == 204)
            ensure(
                selection.result().status_code
                == (201 if order == "selection_first" else 422)
            )
    finally:
        event.remove(engine, "before_cursor_execute", observe)
        event.remove(engine, "after_cursor_execute", after)
    with setup.engine.connect() as observer:
        active = observer.scalar(
            select(
                PaymentMethod.active if resource == "payment" else Category.is_active
            ).where(model.id == candidate)
        )
        ensure(active is False)
    if order == "deactivation_first":
        after_state = snapshot_aggregate_database(setup.engine)
        changed = 4 if resource == "payment" else 3
        ensure(
            all(
                before.rows[index] == after_state.rows[index]
                for index in range(8)
                if index != changed
            )
        )


@private_transaction_failures
def test_http_detail_returns_complete_old_snapshot_then_complete_new_aggregate(
    transaction_api_setup: AggregateSetup,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    setup = transaction_api_setup
    service = services()
    key = create(setup)
    old = call(setup, key=key).json()
    loaded, release = Event(), Event()
    original = service._target

    def target(**kwargs: Any) -> Any:
        row = original(**kwargs)
        if _phase.get() == "reader" and not kwargs["lock"]:
            loaded.set()
            if not release.wait(5):
                raise RuntimeError("Synthetic HTTP detail gate timed out")
        return row

    monkeypatch.setattr(service, "_target", target)
    witnesses: list[CreationWitness] = []
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(operation, setup, "reader", witnesses, "GET", key=key)
        try:
            ensure(loaded.wait(3) and not future.done())
            changed = call(
                setup,
                "PATCH",
                key=key,
                json={
                    "amount": "13",
                    "currency": "EUR",
                    "occurred_on": "2026-02-03",
                    "occurred_at": "2026-02-03T12:00:00Z",
                    "transaction_kind": "adjustment",
                    "merchant_display_name": "Private new HTTP merchant",
                    "source_name": "Private new HTTP source",
                    "notes": "Private new HTTP notes",
                    "allocations": [
                        {"category_id": str(setup.categories["a"][1]), "amount": "13"}
                    ],
                },
            )
            ensure(changed.status_code == 200)
        finally:
            release.set()
        response = future.result(timeout=12)
    setup.ownership.reconcile_batch(tuple(witnesses))
    ensure(response.status_code == 200 and response.json() == old)
    ensure(call(setup, key=key).json() == changed.json())


@private_transaction_failures
def test_http_scoped_exists_list_sees_no_partial_gated_save(
    transaction_api_setup: AggregateSetup,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    setup = transaction_api_setup
    service = services()
    key = create(setup)
    old = call(setup, key=key).json()
    old.pop("notes")
    old.pop("allocations")
    old.pop("items")
    inserted, release = Event(), Event()
    original = service._insert_transaction_audit

    def audit(**kwargs: Any) -> None:
        original(**kwargs)
        if _phase.get() == "writer":
            inserted.set()
            if not release.wait(5):
                raise RuntimeError("Synthetic HTTP list gate timed out")

    monkeypatch.setattr(service, "_insert_transaction_audit", audit)
    witnesses: list[CreationWitness] = []
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(
            operation,
            setup,
            "writer",
            witnesses,
            "PATCH",
            key=key,
            json={
                "amount": "13",
                "notes": "Private gated new notes",
                "allocations": [
                    {"category_id": str(setup.categories["a"][1]), "amount": "13"}
                ],
            },
        )
        try:
            ensure(inserted.wait(3) and not future.done())
            response = call(
                setup, params={"category_id": str(setup.categories["a"][0])}
            )
            ensure(
                response.status_code == 200 and response.json()["transactions"] == [old]
            )
            ensure(
                call(
                    setup, params={"category_id": str(setup.categories["a"][1])}
                ).json()["transactions"]
                == []
            )
        finally:
            release.set()
        ensure(future.result(timeout=12).status_code == 200)
    setup.ownership.reconcile_batch(tuple(witnesses))
    ensure(
        call(setup, params={"category_id": str(setup.categories["a"][0])}).json()[
            "transactions"
        ]
        == []
    )
    ensure(
        len(
            call(setup, params={"category_id": str(setup.categories["a"][1])}).json()[
                "transactions"
            ]
        )
        == 1
    )

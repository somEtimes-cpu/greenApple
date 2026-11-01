"""Native, process-local defects. Every child owns its entire PostgreSQL DB."""

import inspect
import textwrap
from contextvars import ContextVar
from typing import Any

import pytest
from _pytest.raises import RaisesExc
from fastapi.routing import APIRoute
from sqlalchemy import event, func, select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from test_transaction_api_http import call
from test_transaction_api_writes_postgres import data, save
from transaction_api_support import AggregateSetup
from transaction_support import ensure, private_transaction_failures

from app.auth.ledger import InsufficientLedgerRole
from app.http import inputs
from app.http import responses as http_responses
from app.models import (
    AllocationSource,
    AuditEvent,
    PaymentMethod,
    Transaction,
    TransactionAllocation,
)
from app.transactions import allocations as primitive
from app.transactions import http, service
from app.transactions.allocations_contracts import (
    AllocationCategoryNotFound,
    AllocationInput,
)
from app.transactions.contracts import (
    TransactionDetail,
    TransactionPaymentMethodNotFound,
)

PREFIX = "backend/tests/test_transaction_api_"
NATIVE = "backend/tests/transaction_api_sensitivity_control.py::test_native_detector"
TARGETS = {
    "list_scope": PREFIX
    + "isolation_postgres.py::test_transaction_http_tenant_matrix[list-a]",
    "item_scope": PREFIX + "isolation_postgres.py::"
    "test_foreign_parent_matches_missing_in_own_ledger[detail-confirmed-a]",
    "route_role": PREFIX + "http.py::test_transaction_auth_before_validation[create]",
    "detail_isolation": PREFIX
    + "reads_postgres.py::test_detail_is_one_repeatable_read_snapshot",
    "payment_active": PREFIX
    + "http.py::test_http_fixed_error_mapping_and_complete_rollback[payment]",
    "catch_allocation": PREFIX + "writes_postgres.py::"
    "test_financial_change_requires_explicit_full_set_and_exact_total",
    "presence_change": PREFIX
    + "writes_postgres.py::test_patch_audit_uses_actual_aggregate_change[neither]",
    "ignore_allocation_change": NATIVE,
    "catch_audit": PREFIX + "writes_postgres.py::"
    "test_audit_or_materialization_failure_rolls_back_aggregate[patch-runtime]",
    "copy_metadata": PREFIX
    + "writes_postgres.py::test_create_balanced_confirmed_manual_aggregate[purchase]",
    "repeat_void": PREFIX
    + "writes_postgres.py::test_void_preserves_every_financial_field_and_is_idempotent",
    "edit_void": PREFIX
    + "writes_postgres.py::test_void_preserves_every_financial_field_and_is_idempotent",
    "correlation_dedupe": PREFIX
    + "writes_postgres.py::test_repeated_request_id_is_only_correlation",
    "correlation_ownership": NATIVE,
    "premature_response": PREFIX
    + "http.py::test_http_response_construction_waits_for_commit",
    "stream_cap": PREFIX
    + "http.py::test_transaction_body_transport_contract[oversized_actual]",
    "money_numeric": PREFIX
    + "http.py::test_transaction_json_rejects_original_invalid_values[numeric]",
    "money_scale": PREFIX
    + "http.py::test_transaction_json_rejects_original_invalid_values[bad_amount]",
    "receipt_ownership": NATIVE,
    **dict.fromkeys(
        (
            "payment_scope",
            "category_scope",
            "service_role",
            "client_actor",
            "payment_share",
            "skip_primitive",
            "skip_audit",
            "split_audit",
            "wrong_actor",
            "precommit_ownership",
        ),
        NATIVE,
    ),
}


def replace(state: Any, module: Any, name: str, old: str, new: str) -> None:
    function = getattr(module, name)
    source = textwrap.dedent(inspect.getsource(function))
    if source.count(old) != 1:
        raise RuntimeError("Mutation anchor mismatch")
    # Keep live globals so native test-body fault injections remain effective.
    # Undo records the original BEFORE exec replaces its module binding.
    state.patch.setattr(module, name, function)
    exec(
        compile(source.replace(old, new), "<disposable aggregate defect>", "exec"),
        inspect.unwrap(function).__globals__,
    )
    if module is service and hasattr(http, name):
        state.patch.setattr(http, name, getattr(module, name))
    state.armed = True


def _audit_source(event: str, indent: int) -> str:
    return textwrap.indent(
        "insert_transaction_audit(\n"
        "    connection=connection,\n"
        "    access=access,\n"
        "    transaction_id=transaction_id,\n"
        f'    event_type="transaction.{event}",\n'
        "    request_id=correlation,\n"
        ")\n",
        " " * indent,
    )


def install(item: Any, state: Any) -> None:
    import test_transaction_api_http as helpers
    import transaction_api_support as support

    setup = item.funcargs["transaction_api_setup"]
    original_exit = RaisesExc.__exit__

    def raised(self: Any, kind: Any, value: Any, tb: Any) -> Any:
        if kind is None and state.armed:
            state.detected = True
            state.save()
        return original_exit(self, kind, value, tb)

    state.patch.setattr(RaisesExc, "__exit__", raised)
    case = state.case
    if case == "list_scope":
        # The list query is built in app.transactions.search; service holds its
        # own import binding, so rebind it to the unscoped mutant as well.
        from app.transactions import search

        replace(
            state,
            search,
            "history_statement",
            ").where(Transaction.ledger_id == ledger_id)",
            ")",
        )
        state.patch.setattr(service, "history_statement", search.history_statement)
    elif case == "item_scope":
        replace(
            state,
            service,
            "_target",
            "Transaction.ledger_id == access.ledger_id, "
            "Transaction.id == transaction_id",
            "Transaction.id == transaction_id",
        )
    elif case == "payment_scope":
        replace(
            state,
            service,
            "_payment",
            "PaymentMethod.ledger_id == access.ledger_id,",
            "",
        )
    elif case == "category_scope":
        replace(
            state,
            primitive,
            "replace_allocations_in_transaction",
            "Category.ledger_id == access.ledger_id,",
            "",
        )
        state.patch.setattr(
            service,
            "replace_allocations_in_transaction",
            primitive.replace_allocations_in_transaction,
        )
    elif case == "route_role":
        route = next(
            route
            for route in http.router.routes
            if isinstance(route, APIRoute)
            and getattr(route, "path", None)
            == "/api/v1/ledgers/{ledger_id}/transactions"
            and "POST" in (route.methods or set())
        )
        dependency = next(
            dependency
            for dependency in route.dependant.dependencies
            if dependency.name == "access"
        )
        role: Any = dependency.call
        cell = role.__closure__[role.__code__.co_freevars.index("minimum_role")]
        previous = cell.cell_contents
        cell.cell_contents = "viewer"
        state.undo.append(lambda: setattr(cell, "cell_contents", previous))
    elif case == "service_role":
        replace(
            state,
            service,
            "create_transaction",
            'require_minimum_role(access=access, minimum_role="editor")',
            "pass",
        )
    elif case == "client_actor":
        actor: ContextVar[Any] = ContextVar("disposable_client_actor", default=None)
        original = setup.client.request

        def request(*args: Any, **kwargs: Any) -> Any:
            token = actor.set(kwargs.get("headers", {}).get("X-User-ID"))
            try:
                return original(*args, **kwargs)
            finally:
                actor.reset(token)

        state.patch.setattr(setup.client, "request", request)
        state.patch.setattr(service, "_disposable_actor", actor, raising=False)
        replace(
            state,
            service,
            "create_transaction_in_transaction",
            "created_by_user_id=access.user_id,",
            "created_by_user_id=UUID(_disposable_actor.get()),",
        )
    elif case == "detail_isolation":
        replace(
            state,
            service,
            "transaction_resource",
            '"REPEATABLE READ" if mode == "detail" else "READ COMMITTED"',
            '"READ COMMITTED"',
        )
    elif case == "payment_share":
        replace(
            state,
            service,
            "_payment",
            ".with_for_update(read=True, of=PaymentMethod)",
            "",
        )
    elif case == "payment_active":
        replace(
            state,
            service,
            "_payment",
            "if not row.active and candidate != previous:",
            "if False:",
        )
    elif case == "skip_primitive":
        state.patch.setattr(
            service, "replace_allocations_in_transaction", lambda **kwargs: None
        )
    elif case == "catch_allocation":
        old = (
            "allocation_result = replace_allocations_in_transaction(\n"
            "                access=access,\n"
            "                connection=connection,\n"
            "                transaction_id=transaction_id,\n"
            "                allocations=desired,\n"
            "            )"
        )
        replace(
            state,
            service,
            "update_transaction",
            old,
            "try:\n                "
            + old.replace("\n", "\n    ")
            + "\n            except AllocationTotalMismatch:\n"
            "                allocation_result = type(\n"
            "                    'Suppressed', (), {'changed': False})()",
        )
    elif case == "presence_change":
        replace(
            state,
            service,
            "update_transaction",
            "parent_changed = bool(changes)",
            "parent_changed = bool(data.model_fields_set)",
        )
    elif case == "ignore_allocation_change":
        replace(
            state,
            service,
            "update_transaction",
            "if parent_changed or allocation_result.changed:",
            "if parent_changed:",
        )
    elif case in {"skip_audit", "split_audit"}:
        old = _audit_source("created", 4)
        replace(state, service, "create_transaction_in_transaction", old, "")
        if case == "split_audit":
            # Detector aborts before commit; without it this writes audit separately.
            replace(
                state,
                service,
                "create_transaction",
                "    return result",
                "    with transaction_resource(\n"
                "        session=session, mode='write') as connection:\n"
                "        transaction_id = result.id\n"
                "        correlation = _request_correlation_id()\n"
                + _audit_source("created", 8)
                + "    return result",
            )
    elif case == "catch_audit":
        old = _audit_source("updated", 16).rstrip("\n")
        replace(
            state,
            service,
            "update_transaction",
            old,
            "                try:\n    "
            + old.replace("\n", "\n    ")
            + "\n                except RuntimeError:\n                    pass",
        )
    elif case == "wrong_actor":
        # Replace the actual producer below the recording wrapper.
        original = service.insert_transaction_audit

        def audit(**kwargs: Any) -> None:
            creator = kwargs["connection"].scalar(
                select(Transaction.created_by_user_id).where(
                    Transaction.id == kwargs["transaction_id"]
                )
            )
            original(
                **{
                    **kwargs,
                    "access": kwargs["access"].model_copy(update={"user_id": creator}),
                }
            )

        state.patch.setattr(service, "insert_transaction_audit", audit)
    elif case == "copy_metadata":
        # Wrapping producer's connection execution changes the actual SQL bind,
        # without retaining parameters or any raw statement in the witness.
        from sqlalchemy import Connection

        original = Connection.execute

        def execute(self: Any, statement: Any, *args: Any, **kwargs: Any) -> Any:
            if (
                getattr(statement, "is_insert", False)
                and statement.table.name == "audit_events"
            ):
                statement = statement.values(
                    metadata_json={"private": "Synthetic copied financial notes"}
                )
            return original(self, statement, *args, **kwargs)

        state.patch.setattr(Connection, "execute", execute)
    elif case == "repeat_void":
        replace(
            state,
            service,
            "void_transaction",
            'if row["status"] != "voided":',
            "if True:",
        )
    elif case == "edit_void":
        replace(
            state,
            service,
            "update_transaction",
            'if row["status"] == "voided":',
            "if False:",
        )
    elif case == "correlation_dedupe":
        old = (
            '    with transaction_resource(session=session, mode="write")'
            " as connection:"
        )
        new = (
            "    from app.models import AuditEvent\n"
            "    correlation = _request_correlation_id()\n"
            "    with session.bind.connect() as observer:\n"
            "        previous = observer.scalar(\n"
            "            select(AuditEvent.resource_id).where(\n"
            "                AuditEvent.request_id == correlation))\n"
            "    if previous is not None:\n"
            "        with transaction_resource(\n"
            "            session=session, mode='detail') as connection:\n"
            "            body = _detail(connection=connection, access=access,\n"
            "                transaction_id=previous)\n"
            "        return body\n" + old
        )
        replace(state, service, "create_transaction", old, new)
    elif case == "correlation_ownership":
        # Presence of matching correlation is deliberately (and incorrectly)
        # treated as acknowledgement. The native lost-ack test must reject it.
        original = support.AggregateOwnership.reconcile_batch

        def reconcile(self: Any, witnesses: Any) -> None:
            for witness in witnesses:
                if witness.outcome == "uncertain":
                    with self.scenario.engine.connect() as observer:
                        correlation = observer.scalar(
                            select(AuditEvent.request_id).where(
                                AuditEvent.id.in_(witness.audits)
                            )
                        )
                        if correlation and observer.scalar(
                            select(AuditEvent.id).where(
                                AuditEvent.request_id == correlation
                            )
                        ):
                            witness.outcome = "committed"
            original(self, witnesses)

        state.patch.setattr(support.AggregateOwnership, "reconcile_batch", reconcile)
    elif case == "premature_response":
        replace(
            state,
            service,
            "create_transaction_in_transaction",
            "result = _detail(",
            "__import__('app.http.responses', fromlist=['Response']).Response(\n"
            "        b'{}', status_code=201)\n    result = _detail(",
        )
    elif case == "stream_cap":
        state.patch.setitem(http.read_transaction_body.keywords, "max_bytes", 100000)
    elif case in {"money_numeric", "money_scale"}:
        original = inputs.parse_json_body

        def parse(raw: bytes, validate: Any, **kwargs: Any) -> Any:
            import json

            values = json.loads(raw)
            if case == "money_numeric" and type(values.get("amount")) in {int, float}:
                values["amount"] = str(values["amount"])
            if case == "money_scale" and isinstance(values.get("amount"), str):
                from decimal import Decimal

                values["amount"] = format(
                    Decimal(values["amount"]).quantize(Decimal("0.0001")), "f"
                )
            return original(json.dumps(values).encode(), validate, **kwargs)

        state.patch.setattr(http, "parse_json_body", parse)
    elif case == "receipt_ownership":
        replace(
            state,
            helpers,
            "call",
            "ensure(valid)",
            "setup.ownership.parents.discard(witness.target)\n"
            "        setup.ownership.parents.add(UUID(payload['id']))",
        )
    elif case == "precommit_ownership":
        # The wrong outcome is recorded at SQLAlchemy's attempt event; this is
        # not evidence that the driver acknowledged the outer commit.
        original = support.observe_mutation
        from contextlib import contextmanager

        @contextmanager
        def observed(engine: Any) -> Any:
            with original(engine) as witness:

                def attempt(connection: Any) -> None:
                    if id(connection) == witness._connection_id:
                        witness.outcome = "committed"

                event.listen(engine, "commit", attempt)
                try:
                    yield witness
                finally:
                    event.remove(engine, "commit", attempt)

        state.patch.setattr(support, "observe_mutation", observed)
    else:
        raise RuntimeError("Unknown aggregate defect")
    state.armed = True


@private_transaction_failures
def test_native_detector(
    transaction_api_setup: AggregateSetup,
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pre-DML/commit detectors complement the existing real HTTP regressions."""
    from transaction_api_privacy_control import _key

    state = request.node.stash[_key]
    case, setup = state.case, transaction_api_setup
    access = setup.access()
    if case == "receipt_ownership":
        import json

        import test_transaction_api_http as helpers
        from transaction_support import PrivateTransactionFailure

        foreign = save(setup, actor="b", desired=data(setup, "b")).id
        acknowledged: list[tuple[set[Any], set[Any], set[Any]]] = []
        original_reconcile = setup.ownership.reconcile_batch

        def reconciled(witnesses: Any) -> None:
            original_reconcile(witnesses)
            acknowledged.append(
                (
                    set(setup.ownership.parents),
                    set(setup.ownership.allocations),
                    set(setup.ownership.audits),
                )
            )

        monkeypatch.setattr(setup.ownership, "reconcile_batch", reconciled)
        original_response = getattr(http_responses, "Response")

        def receipt(body: bytes, **kwargs: Any) -> Any:
            if kwargs.get("status_code") == 201:
                values = json.loads(body)
                values["id"] = str(foreign)
                body = json.dumps(values).encode()
            return original_response(body, **kwargs)

        monkeypatch.setattr(http_responses, "Response", receipt)
        try:
            with pytest.raises(PrivateTransactionFailure):
                helpers.create(setup)
        finally:
            # Restore only the independently acknowledged witness registry, not
            # IDs from the corrupt receipt or unconfirmed/provisional results.
            if acknowledged:
                for destination, proved in zip(
                    (
                        setup.ownership.parents,
                        setup.ownership.allocations,
                        setup.ownership.audits,
                    ),
                    acknowledged[-1],
                    strict=True,
                ):
                    destination.clear()
                    destination.update(proved)
        return
    if case == "correlation_ownership":
        from dataclasses import replace as copied

        import transaction_api_support as support
        from conftest import migration_config
        from payment_method_support import Methods
        from tenant_support import TenantScenario
        from test_payment_method_schema_postgres import owned_database

        from alembic import command

        with owned_database(setup.engine) as engine:
            command.upgrade(migration_config(engine), "head")
            scenario = TenantScenario(engine)
            try:
                pair = scenario.commit_pair()
                with engine.begin() as connection:
                    category = scenario.insert_category(
                        connection,
                        ledger_id=pair.a.ledger_id,
                        name="Private acknowledgement category",
                        direction_scope="both",
                    )
                owner = support.AggregateOwnership(scenario)
                local = copied(
                    setup,
                    scenario=scenario,
                    pair=pair,
                    ownership=owner,
                    payments=Methods(scenario),
                    categories={"a": (category,)},
                )
                local_access = local.access()
                original_commit = engine.dialect.do_commit
                lost_once = [False]

                def lost(driver: Any) -> None:
                    original_commit(driver)
                    current = support._operation.get()
                    if (
                        not lost_once[0]
                        and current is not None
                        and current._driver_id
                        == id(getattr(driver, "driver_connection", driver))
                    ):
                        lost_once[0] = True
                        raise RuntimeError("Synthetic acknowledgement loss")

                monkeypatch.setattr(engine.dialect, "do_commit", lost)
                with support.observe_mutation(engine) as witness:
                    witness.expect_identity(
                        ledger_id=local_access.ledger_id,
                        user_id=local_access.user_id,
                        event_type="transaction.created",
                    )
                    with Session(engine) as session, pytest.raises(RuntimeError):
                        service.create_transaction(
                            access=local_access, session=session, data=data(local)
                        )
                    ensure(witness.outcome == "uncertain")
                    with pytest.raises(ValueError):
                        owner.reconcile(witness)
                ensure(not owner.parents and not owner.allocations and not owner.audits)
            finally:
                scenario._close()
        return
    if case == "payment_scope":
        foreign = setup.payments.commit_method(
            ledger_id=setup.pair.b.ledger_id, type="cash"
        )
        with (
            Session(setup.engine) as session,
            service.transaction_resource(session=session, mode="write") as connection,
        ):
            with pytest.raises(TransactionPaymentMethodNotFound):
                service._payment(
                    connection=connection,
                    access=access,
                    candidate=foreign,
                    previous=None,
                )
        return
    if case == "category_scope":
        key = setup.commit_parent()
        original_category = primitive._check_category

        def gated_category(row: Any, *args: Any) -> None:
            if row["ledger_id"] != access.ledger_id:
                state.detected = True
                state.save()
                raise AssertionError("Foreign category reached pre-DML eligibility")
            original_category(row, *args)

        monkeypatch.setattr(primitive, "_check_category", gated_category)
        with (
            Session(setup.engine) as session,
            service.transaction_resource(session=session, mode="write") as connection,
        ):
            with pytest.raises(AllocationCategoryNotFound):
                primitive.replace_allocations_in_transaction(
                    connection=connection,
                    access=access,
                    transaction_id=key,
                    allocations=(
                        AllocationInput(
                            category_id=setup.categories["b"][0],
                            amount=__import__("decimal").Decimal("12"),
                            source=AllocationSource.USER,
                            confidence=None,
                            user_confirmed=True,
                        ),
                    ),
                )
        return
    if case == "service_role":
        viewer = setup.access("b", ledger_id=setup.pair.shared_ledger_id)

        def forbidden(**kwargs: Any) -> Any:
            state.detected = True
            state.save()
            raise AssertionError("Viewer reached resource owner")

        monkeypatch.setattr(service, "transaction_resource", forbidden)
        with Session(setup.engine) as session, pytest.raises(InsufficientLedgerRole):
            service.create_transaction(
                access=viewer, session=session, data=data(setup, "shared")
            )
        return
    if case == "payment_share":
        candidate = setup.payments.commit_method(
            ledger_id=access.ledger_id, type="cash"
        )
        with (
            Session(setup.engine) as session,
            service.transaction_resource(session=session, mode="write") as connection,
        ):
            service._payment(
                connection=connection, access=access, candidate=candidate, previous=None
            )
            with setup.engine.connect() as writer, writer.begin() as transaction:
                try:
                    writer.exec_driver_sql("SET LOCAL lock_timeout='40ms'")
                    with pytest.raises(DBAPIError) as caught:
                        writer.execute(
                            update(PaymentMethod)
                            .where(PaymentMethod.id == candidate)
                            .values(active=False)
                        )
                    ensure(getattr(caught.value.orig, "sqlstate", None) == "55P03")
                finally:
                    transaction.rollback()
        return
    if case == "precommit_ownership":
        import transaction_api_support as support

        seen = [False]

        def attempt(connection: Any) -> None:
            witness = support._operation.get()
            if witness is not None and id(connection) == witness._connection_id:
                seen[0] = True
                ensure(witness.commits == 1 and witness.outcome == "active")
                with pytest.raises(ValueError):
                    setup.ownership.reconcile(witness)

        # Install during _detail, after the witness's attempt listener, and
        # remove only after dispatch/commit has completely unwound.
        original = service._detail
        registered = [False]

        def detail(**kwargs: Any) -> TransactionDetail:
            if not registered[0]:
                event.listen(setup.engine, "commit", attempt)
                registered[0] = True
            return original(**kwargs)

        monkeypatch.setattr(service, "_detail", detail)
        try:
            save(setup)
            ensure(seen[0])
        finally:
            if registered[0]:
                event.remove(setup.engine, "commit", attempt)
        return
    original_detail = service._detail
    expected_actor = [access.user_id]
    expected_events = [1]

    def checked_detail(**kwargs: Any) -> TransactionDetail:
        connection, key = kwargs["connection"], kwargs["transaction_id"]
        if case == "skip_primitive":
            good = (
                connection.scalar(
                    select(func.count())
                    .select_from(TransactionAllocation)
                    .where(TransactionAllocation.transaction_id == key)
                )
                == 1
            )
        elif case in {"skip_audit", "split_audit", "ignore_allocation_change"}:
            good = (
                connection.scalar(
                    select(func.count())
                    .select_from(AuditEvent)
                    .where(AuditEvent.resource_id == key)
                )
                == expected_events[0]
            )
        elif case == "client_actor":
            good = (
                connection.scalar(
                    select(Transaction.created_by_user_id).where(Transaction.id == key)
                )
                == expected_actor[0]
            )
        elif case == "wrong_actor":
            good = (
                connection.scalar(
                    select(AuditEvent.user_id)
                    .where(AuditEvent.resource_id == key)
                    .order_by(AuditEvent.created_at.desc())
                    .limit(1)
                )
                == expected_actor[0]
            )
        else:
            raise AssertionError("Unknown native detector")
        if not good:
            state.detected = True
            state.save()
        ensure(good)
        return original_detail(**kwargs)

    monkeypatch.setattr(service, "_detail", checked_detail)
    if case == "client_actor":
        from tenant_support import auth_headers

        response = call(
            setup,
            "POST",
            headers={
                **auth_headers(setup.token_for(subject=setup.pair.a.subject)),
                "X-User-ID": str(setup.pair.b.user_id),
            },
            json=data(setup).model_dump(mode="json"),
        )
        ensure(response.status_code == 201)
    elif case == "wrong_actor":
        from app.transactions.contracts import TransactionPatch

        shared = setup.pair.shared_ledger_id
        assert shared is not None
        setup.scenario.commit_role_change(
            user_id=setup.pair.b.user_id, ledger_id=shared, role="editor"
        )
        key = save(setup, ledger_id=shared, desired=data(setup, "shared")).id
        expected_actor[0] = setup.pair.b.user_id
        save(
            setup,
            actor="b",
            ledger_id=shared,
            key=key,
            desired=TransactionPatch(notes="Private shared audit change"),
        )
    elif case == "ignore_allocation_change":
        from app.transactions.contracts import TransactionPatch

        key = save(setup).id
        expected_events[0] = 2
        save(
            setup,
            key=key,
            desired=TransactionPatch.model_validate(
                {
                    "allocations": [
                        {"category_id": setup.categories["a"][1], "amount": "12"}
                    ]
                }
            ),
        )
    else:
        save(setup)

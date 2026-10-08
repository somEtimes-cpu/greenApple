from decimal import Decimal
from importlib import import_module
from typing import Any

import pytest
from frontend_transaction_support import private_financial_failures
from sqlalchemy import event, select
from transaction_support import ensure

from app.models import Transaction

pytest_plugins = ["transaction_support", "transaction_api_support"]


@private_financial_failures
def test_financial_browser_harness_is_available() -> None:
    ensure(
        hasattr(import_module("frontend_transaction_support"), "FinancialBrowserSetup")
    )


@private_financial_failures
def test_real_app_threadpool_commit_is_independently_owned(
    request: pytest.FixtureRequest,
) -> None:
    with import_module("frontend_transaction_support").financial_setup(
        request
    ) as setup:
        response = setup.call("POST", setup.path(), json=setup.purchase())
        ensure(response.status_code == 201)
        setup.wrapper.wait_idle()
        setup.reconcile()
        witnesses = setup.wrapper.witnesses
        ensure(len(witnesses) == 1)
        witness = witnesses[0]
        ensure(
            witness.outcome == "committed"
            and not witness.invalid
            and witness.commits == 1
        )
        ensure(witness._engine_id == id(setup.app.state.provisioning_engine))
        ensure(witness._engine_id != id(setup.aggregate.engine))
        ensure(
            witness.parents == setup.aggregate.ownership.parents
            and len(witness.parents) == 1
        )
        with setup.aggregate.engine.connect() as observer:
            ensure(
                observer.scalar(
                    select(Transaction.amount).where(Transaction.id == witness.target)
                )
                == Decimal("0.3000")
            )


@private_financial_failures
def test_rejected_and_unknown_credentials_grant_no_ownership(
    request: pytest.FixtureRequest,
) -> None:
    support = import_module("frontend_transaction_support")
    with support.financial_setup(request) as setup:
        before = setup.snapshot()
        ensure(
            setup.call(
                "POST", setup.path(), json=setup.purchase(), token="invalid"
            ).status_code
            == 401
        )
        invalid = setup.purchase()
        invalid["amount"] = "0.30001"
        ensure(setup.call("POST", setup.path(), json=invalid).status_code == 422)
        setup.reconcile()
        ensure(not setup.aggregate.ownership.parents and setup.snapshot() == before)
        ensure(all(w.outcome == "unstarted" for w in setup.wrapper.witnesses))
        ensure(not any("/_financial/" in path for path in setup.app.openapi()["paths"]))
        ensure(
            setup.call(
                "POST", "/api/v1/_financial/desktop-chromium/release", token="invalid"
            ).status_code
            == 404
        )


@private_financial_failures
def test_response_ids_and_matching_fields_cannot_grant_cleanup_ownership(
    request: pytest.FixtureRequest,
) -> None:
    support = import_module("transaction_api_support")
    with import_module("frontend_transaction_support").financial_setup(
        request
    ) as setup:
        setup.call("POST", setup.path(), json=setup.purchase())
        setup.wrapper.wait_idle()
        actual = setup.wrapper.witnesses[0]
        forged = support.CreationWitness(
            target=actual.target, ledger_id=actual.ledger_id, user_id=actual.user_id
        )
        setup.aggregate.ownership.reconcile(forged)
        ensure(not setup.aggregate.ownership.parents)
        forged.parents = {actual.target}
        rejected = False
        try:
            setup.aggregate.ownership.reconcile(forged)
        except ValueError:
            rejected = True
        ensure(rejected and not setup.aggregate.ownership.parents)
        setup.reconcile()
        ensure(len(setup.aggregate.ownership.parents) == 1)


@private_financial_failures
def test_held_response_keeps_observation_until_actual_worker_finishes(
    request: pytest.FixtureRequest,
) -> None:
    from concurrent.futures import ThreadPoolExecutor

    with import_module("frontend_transaction_support").financial_setup(
        request
    ) as setup:
        setup.wrapper.hold_next()
        with ThreadPoolExecutor() as workers:
            pending = workers.submit(
                setup.call, "POST", setup.path(), json=setup.purchase()
            )
            try:
                ensure(setup.wrapper.held.wait(5))
                ensure(setup.wrapper.active == 1 and not setup.wrapper.witnesses)
                rejected = False
                try:
                    setup.reconcile()
                except ValueError:
                    rejected = True
                ensure(rejected and not pending.done())
            finally:
                setup.wrapper.release.set()
            ensure(pending.result(5).status_code == 201)
        setup.reconcile()
        ensure(len(setup.aggregate.ownership.parents) == 1)


@private_financial_failures
def test_actual_rollback_confers_no_cleanup_ownership(
    request: pytest.FixtureRequest,
) -> None:
    with import_module("frontend_transaction_support").financial_setup(
        request
    ) as setup:
        before = setup.snapshot()

        def fail_audit(
            connection: Any,
            cursor: Any,
            statement: Any,
            parameters: Any,
            context: Any,
            executemany: bool,
        ) -> None:
            if (
                context.isinsert
                and context.compiled.statement.table.name == "audit_events"
            ):
                raise RuntimeError("Owned synthetic rollback")

        engine = setup.app.state.provisioning_engine
        event.listen(engine, "after_cursor_execute", fail_audit)
        try:
            ensure(
                setup.call("POST", setup.path(), json=setup.purchase()).status_code
                == 500
            )
        finally:
            setup.wrapper.wait_idle()
            event.remove(engine, "after_cursor_execute", fail_audit)
        setup.reconcile()
        ensure(setup.wrapper.witnesses[0].outcome == "rolled_back")
        ensure(not setup.aggregate.ownership.parents and setup.snapshot() == before)


@private_financial_failures
def test_client_timeout_does_not_release_actual_worker_hooks(
    request: pytest.FixtureRequest,
) -> None:
    import httpx
    from transaction_api_support import _driver_spies

    with import_module("frontend_transaction_support").financial_setup(
        request
    ) as setup:
        setup.wrapper.hold_next()
        timed_out = False
        try:
            setup.call("POST", setup.path(), json=setup.purchase(), timeout=0.2)
        except httpx.ReadTimeout:
            timed_out = True
        try:
            ensure(timed_out and setup.wrapper.held.is_set())
            ensure(
                setup.wrapper.active == 1
                and setup.app.state.provisioning_engine in _driver_spies
            )
        finally:
            setup.wrapper.release.set()
            setup.wrapper.wait_idle()
        ensure(setup.app.state.provisioning_engine not in _driver_spies)
        setup.reconcile()
        ensure(len(setup.aggregate.ownership.parents) == 1)

from typing import Any
from uuid import uuid4

import pytest
from allocation_support import (
    AllocationSetup,
    commit_replacement,
    configure_owner,
    snapshot_allocation_database,
)
from allocation_support import allocation_setup as _allocation_setup
from sqlalchemy import event, update
from sqlalchemy.orm import Session
from tenant_support import auth_headers, verify_token
from test_allocation_service_postgres import desired
from test_category_http import path
from transaction_support import ensure, private_transaction_failures

from app.auth.ledger import (
    InsufficientLedgerRole,
    LedgerNotFound,
    require_ledger_access,
)
from app.models import Transaction
from app.transactions.allocations import replace_allocations_in_transaction
from app.transactions.allocations_contracts import (
    AllocationCategoryIneligible,
    AllocationCategoryNotFound,
    AllocationTransactionNotFound,
)

allocation_setup = _allocation_setup
pytest_plugins = ["transaction_support", "allocation_support"]


@pytest.mark.parametrize("actor", ["a", "b"])
@pytest.mark.parametrize("target", ["transaction", "category"])
@private_transaction_failures
def test_missing_equals_foreign_with_complete_preservation(
    allocation_setup: AllocationSetup, actor: str, target: str
) -> None:
    setup = allocation_setup
    other = "b" if actor == "a" else "a"
    access = setup.access(actor)
    before = snapshot_allocation_database(setup.scenario.engine)
    outcomes = []
    for foreign in (False, True):
        key = setup.parents[other] if foreign else uuid4()
        supplied = desired(setup, "682.1723", actor=actor)
        if target == "category":
            supplied = (
                supplied[0].model_copy(
                    update={
                        "category_id": setup.categories[other][0]
                        if foreign
                        else uuid4()
                    }
                ),
            )
            key = setup.parents[actor]
        try:
            with setup.scenario.engine.begin() as connection:
                configure_owner(connection)
                replace_allocations_in_transaction(
                    access=access,
                    connection=connection,
                    transaction_id=key,
                    allocations=supplied,
                )
        except (AllocationTransactionNotFound, AllocationCategoryNotFound) as error:
            outcomes.append((type(error), error.args))
    expected = (
        AllocationTransactionNotFound
        if target == "transaction"
        else AllocationCategoryNotFound
    )
    ensure(
        len(outcomes) == 2 and outcomes[0] == outcomes[1] and outcomes[0][0] is expected
    )
    ensure(snapshot_allocation_database(setup.scenario.engine) == before)


@private_transaction_failures
def test_allocation_service_ab_matrix_and_fresh_roles(
    allocation_setup: AllocationSetup,
) -> None:
    setup = allocation_setup
    for actor in ("a", "b"):
        result = commit_replacement(
            setup, desired(setup, "682.1723", actor=actor), actor=actor
        )
        ensure(
            tuple(row.category_id for row in result.allocations)
            == (setup.categories[actor][0],)
        )
    shared = setup.pair.shared_ledger_id
    ensure(shared is not None)
    assert shared is not None
    editor = setup.access("a", ledger_id=shared)
    viewer = setup.access("b", ledger_id=shared)
    with setup.scenario.engine.begin() as connection:
        configure_owner(connection)
        provisional = replace_allocations_in_transaction(
            access=editor,
            connection=connection,
            transaction_id=setup.parents["shared"],
            allocations=desired(setup, "682.1723", actor="shared"),
        )
    setup.ownership.record_committed_creations(
        ids=tuple(row.id for row in provisional.allocations)
    )
    before = snapshot_allocation_database(setup.scenario.engine)
    with setup.scenario.engine.begin() as connection:
        configure_owner(connection)
        calls = [0]

        def count(
            conn: Any,
            cursor: Any,
            statement: str,
            parameters: Any,
            context: Any,
            many: bool,
        ) -> None:
            calls[0] += 1

        event.listen(connection, "before_cursor_execute", count)
        try:
            with pytest.raises(InsufficientLedgerRole):
                replace_allocations_in_transaction(
                    access=viewer,
                    connection=connection,
                    transaction_id=setup.parents["shared"],
                    allocations=(),
                )
            ensure(calls[0] == 0)
        finally:
            event.remove(connection, "before_cursor_execute", count)
    ensure(snapshot_allocation_database(setup.scenario.engine) == before)
    token = setup.token_for(subject=setup.pair.a.subject)
    setup.scenario.commit_role_change(
        user_id=setup.pair.a.user_id, ledger_id=setup.pair.a.ledger_id, role="viewer"
    )
    downgraded = snapshot_allocation_database(setup.scenario.engine)
    ensure(setup.access().role == "viewer")
    with pytest.raises(InsufficientLedgerRole):
        commit_replacement(setup, desired(setup, "682.1723"))
    ensure(snapshot_allocation_database(setup.scenario.engine) == downgraded)
    setup.scenario.commit_membership_removal(
        user_id=setup.pair.a.user_id, ledger_id=setup.pair.a.ledger_id
    )
    revoked = snapshot_allocation_database(setup.scenario.engine)
    for subject_token in (token, setup.token_for(subject=str(uuid4()))):
        identity = verify_token(setup.client, token=subject_token)
        with pytest.raises(LedgerNotFound), Session(setup.scenario.engine) as session:
            require_ledger_access(
                identity=identity,
                ledger_id=setup.pair.a.ledger_id,
                minimum_role="editor",
                session=session,
                trusted_issuer=identity.issuer,
            )
    ensure(snapshot_allocation_database(setup.scenario.engine) == revoked)


@private_transaction_failures
def test_category_and_void_history_preserved(allocation_setup: AllocationSetup) -> None:
    setup = allocation_setup
    selected = desired(setup, "682.1723")
    original = commit_replacement(setup, selected)
    before = snapshot_allocation_database(setup.scenario.engine)
    url = path(setup.pair.a.ledger_id, setup.categories["a"][0])
    headers = auth_headers(setup.token_for(subject=setup.pair.a.subject))
    response = setup.client.delete(url, headers=headers)
    ensure(response.status_code == 204)
    ensure(
        snapshot_allocation_database(setup.scenario.engine).rows[-2:]
        == before.rows[-2:]
    )
    retained = commit_replacement(setup, selected)
    ensure(not retained.changed and retained.allocations == original.allocations)
    commit_replacement(setup, desired(setup, "682.1723", indexes=(1,)))
    with pytest.raises(AllocationCategoryIneligible):
        commit_replacement(setup, selected)
    before_reactivation = snapshot_allocation_database(setup.scenario.engine)
    ensure(
        setup.client.patch(url, headers=headers, json={"is_active": True}).status_code
        == 200
    )
    ensure(
        snapshot_allocation_database(setup.scenario.engine).rows[-2:]
        == before_reactivation.rows[-2:]
    )
    renewed = commit_replacement(setup, selected)
    ensure(renewed.allocations[0].id != original.allocations[0].id)
    child_before = snapshot_allocation_database(setup.scenario.engine).rows[-1]
    with setup.scenario.engine.begin() as connection:
        connection.execute(
            update(Transaction)
            .where(Transaction.id == setup.parents["a"])
            .values(status="voided")
        )
    ensure(snapshot_allocation_database(setup.scenario.engine).rows[-1] == child_before)
    ensure(not commit_replacement(setup, selected).changed)
    system_before = snapshot_allocation_database(setup.scenario.engine)
    ensure(
        setup.client.delete(
            path(setup.pair.a.ledger_id, setup.categories["a"][4]), headers=headers
        ).status_code
        == 409
    )
    ensure(snapshot_allocation_database(setup.scenario.engine) == system_before)

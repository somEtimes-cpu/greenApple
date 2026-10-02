from collections.abc import Callable
from contextlib import AbstractContextManager
from itertools import product
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, delete, insert, select
from sqlalchemy.exc import IntegrityError
from tenant_support import TenantPair, TenantScenario

from app.auth.ledger import Role
from app.models import Category, Ledger, LedgerMembership, User

ScenarioFactory = Callable[[], AbstractContextManager[TenantScenario]]


def pair_rows(engine: Engine, pair: TenantPair) -> list[list[Any]]:
    users = [pair.a.user_id, pair.b.user_id]
    ledgers = [pair.a.ledger_id, pair.b.ledger_id]
    if pair.shared_ledger_id is not None:
        ledgers.append(pair.shared_ledger_id)
    with engine.connect() as connection:
        return [
            list(
                connection.execute(
                    select(User).where(User.id.in_(users)).order_by(User.id)
                )
            ),
            list(
                connection.execute(
                    select(Ledger).where(Ledger.id.in_(ledgers)).order_by(Ledger.id)
                )
            ),
            list(
                connection.execute(
                    select(LedgerMembership)
                    .where(
                        LedgerMembership.ledger_id.in_(ledgers),
                        LedgerMembership.user_id.in_(users),
                    )
                    .order_by(LedgerMembership.ledger_id, LedgerMembership.user_id)
                )
            ),
            list(
                connection.execute(
                    select(Category)
                    .where(Category.ledger_id.in_(ledgers))
                    .order_by(Category.id)
                )
            ),
        ]


def test_commit_pair_is_distinct_despite_matching_metadata(
    tenant_scenario: ScenarioFactory, provisioning_engine: Engine
) -> None:
    with tenant_scenario() as scenario:
        first, second = scenario.commit_pair(), scenario.commit_pair()
        assert first.shared_ledger_id is None
        assert (
            len({first.a.subject, first.b.subject, second.a.subject, second.b.subject})
            == 4
        )
        for pair in (first, second):
            assert (
                pair.a.user_id != pair.b.user_id
                and pair.a.ledger_id != pair.b.ledger_id
            )
            for actor in (pair.a, pair.b):
                with pytest.raises(ValueError):
                    UUID(actor.subject)
            rows = pair_rows(provisioning_engine, pair)
            assert len(rows[0]) == len(rows[1]) == len(rows[2]) == 2 and rows[3] == []
            assert {row.email for row in rows[0]} == {"same@example.invalid"}
            assert {row.display_name for row in rows[0]} == {"Same"}
            assert {row.name for row in rows[1]} == {"Personal"}
            assert {(row.ledger_id, row.user_id, row.role) for row in rows[2]} == {
                (pair.a.ledger_id, pair.a.user_id, "owner"),
                (pair.b.ledger_id, pair.b.user_id, "owner"),
            }


@pytest.mark.parametrize(
    "roles", list(product(("viewer", "editor", "owner"), repeat=2))
)
def test_shared_memberships_are_explicit(
    tenant_scenario: ScenarioFactory,
    provisioning_engine: Engine,
    roles: tuple[str, str],
) -> None:
    with tenant_scenario() as scenario:
        pair = scenario.commit_pair(shared_roles=cast(tuple[Role, Role], roles))
        assert pair.shared_ledger_id is not None
        rows = pair_rows(provisioning_engine, pair)
        assert len(rows[1]) == 3
        assert {(row.ledger_id, row.user_id, row.role) for row in rows[2]} == {
            (pair.a.ledger_id, pair.a.user_id, "owner"),
            (pair.b.ledger_id, pair.b.user_id, "owner"),
            (pair.shared_ledger_id, pair.a.user_id, roles[0]),
            (pair.shared_ledger_id, pair.b.user_id, roles[1]),
        }


@pytest.mark.parametrize("commit", [False, True], ids=["rollback", "commit"])
def test_insert_helpers_do_not_commit(
    tenant_scenario: ScenarioFactory, provisioning_engine: Engine, commit: bool
) -> None:
    with tenant_scenario() as scenario, provisioning_engine.connect() as connection:
        with connection.begin() as transaction:
            user = scenario.insert_user(connection, subject="synthetic-" + str(uuid4()))
            ledger = scenario.insert_ledger(connection)
            scenario.insert_membership(
                connection, user_id=user, ledger_id=ledger, role="owner"
            )
            category = scenario.insert_category(
                connection, ledger_id=ledger, name="Witness", direction_scope="both"
            )
            assert (
                transaction.is_active
                and connection.scalar(select(User.id).where(User.id == user)) == user
            )
            with provisioning_engine.connect() as observer:
                for column, key in [
                    (User.id, user),
                    (Ledger.id, ledger),
                    (Category.id, category),
                ]:
                    assert observer.scalar(select(column).where(column == key)) is None
            if commit:
                transaction.commit()
            else:
                transaction.rollback()
        with provisioning_engine.connect() as observer:
            for column, key in [
                (User.id, user),
                (Ledger.id, ledger),
                (Category.id, category),
            ]:
                assert (
                    observer.scalar(select(column).where(column == key)) is not None
                ) == commit


def test_factory_preconditions_have_no_sql(
    tenant_scenario: ScenarioFactory,
    provisioning_engine: Engine,
) -> None:
    with tenant_scenario() as scenario, tenant_scenario() as other:
        pair = other.commit_pair()
        with provisioning_engine.connect() as connection:
            with pytest.raises(ValueError):
                scenario.insert_user(connection, subject="synthetic")
            assert not connection.in_transaction()
            with connection.begin():
                with pytest.raises(ValueError):
                    scenario.insert_category(
                        connection,
                        ledger_id=pair.a.ledger_id,
                        name="Forbidden",
                        direction_scope="both",
                    )
                with pytest.raises(ValueError):
                    scenario.insert_membership(
                        connection,
                        user_id=pair.a.user_id,
                        ledger_id=pair.a.ledger_id,
                        role="owner",
                    )


def test_factories_use_real_constraints(
    tenant_scenario: ScenarioFactory,
    provisioning_engine: Engine,
) -> None:
    with tenant_scenario() as scenario:
        pair = scenario.commit_pair()
        with provisioning_engine.begin() as connection:
            ids = [
                scenario.insert_category(
                    connection,
                    ledger_id=actor.ledger_id,
                    name="Witness",
                    direction_scope="both",
                    is_active=False,
                    is_system=True,
                    sort_order=7,
                )
                for actor in (pair.a, pair.b)
            ]
        with pytest.raises(IntegrityError), provisioning_engine.begin() as connection:
            scenario.insert_category(
                connection,
                ledger_id=pair.a.ledger_id,
                name="wItNeSs",
                direction_scope="outflow",
            )
        with pytest.raises(IntegrityError), provisioning_engine.begin() as connection:
            scenario.insert_membership(
                connection, user_id=pair.a.user_id, ledger_id=uuid4(), role="viewer"
            )
        with provisioning_engine.connect() as connection:
            rows = connection.execute(
                select(Category).where(Category.id.in_(ids))
            ).all()
        assert len(rows) == 2 and ids[0] != ids[1]
        for row in rows:
            assert (
                row.direction_scope,
                row.is_active,
                row.is_system,
                row.sort_order,
            ) == ("both", False, True, 7)
            assert (
                row.created_at.tzinfo is not None and row.updated_at.tzinfo is not None
            )


def test_borrowed_ledger_survives_cleanup(
    tenant_scenario: ScenarioFactory,
    provisioning_engine: Engine,
) -> None:
    with tenant_scenario() as b:
        pair_b = b.commit_pair()
        with provisioning_engine.begin() as connection:
            category = b.insert_category(
                connection,
                ledger_id=pair_b.a.ledger_id,
                name="Witness",
                direction_scope="both",
            )
        before = pair_rows(provisioning_engine, pair_b)
        with tenant_scenario() as a:
            pair_a = a.commit_pair()
            with provisioning_engine.begin() as connection:
                a.insert_membership(
                    connection,
                    user_id=pair_a.a.user_id,
                    ledger_id=pair_b.a.ledger_id,
                    role="viewer",
                )
                a.insert_membership(
                    connection,
                    user_id=pair_b.a.user_id,
                    ledger_id=pair_a.a.ledger_id,
                    role="editor",
                )
        assert pair_rows(provisioning_engine, pair_b) == before
        assert pair_rows(provisioning_engine, pair_a) == [[], [], [], []]
        with provisioning_engine.connect() as connection:
            assert (
                connection.scalar(select(Category.id).where(Category.id == category))
                == category
            )
            assert (
                connection.scalar(
                    select(LedgerMembership.user_id).where(
                        LedgerMembership.user_id == pair_a.a.user_id,
                        LedgerMembership.ledger_id == pair_b.a.ledger_id,
                    )
                )
                is None
            )


def test_failed_insert_does_not_adopt_existing_membership(
    tenant_scenario: ScenarioFactory,
    provisioning_engine: Engine,
) -> None:
    with tenant_scenario() as b, tenant_scenario() as a:
        pair_a, pair_b = a.commit_pair(), b.commit_pair()
        with provisioning_engine.begin() as connection:
            b.insert_membership(
                connection,
                user_id=pair_b.a.user_id,
                ledger_id=pair_a.a.ledger_id,
                role="viewer",
            )
        try:
            with (
                pytest.raises(IntegrityError),
                provisioning_engine.begin() as connection,
            ):
                a.insert_membership(
                    connection,
                    user_id=pair_b.a.user_id,
                    ledger_id=pair_a.a.ledger_id,
                    role="editor",
                )
            with pytest.raises(IntegrityError):
                a.cleanup()
            with provisioning_engine.connect() as connection:
                assert (
                    connection.scalar(
                        select(LedgerMembership.role).where(
                            LedgerMembership.user_id == pair_b.a.user_id,
                            LedgerMembership.ledger_id == pair_a.a.ledger_id,
                        )
                    )
                    == "viewer"
                )
        finally:
            b.commit_membership_removal(
                user_id=pair_b.a.user_id, ledger_id=pair_a.a.ledger_id
            )


def test_cleanup_rolls_back_on_unowned_child(
    tenant_scenario: ScenarioFactory,
    provisioning_engine: Engine,
) -> None:
    with tenant_scenario() as scenario:
        pair = scenario.commit_pair()
        with provisioning_engine.begin() as connection:
            scenario.insert_category(
                connection,
                ledger_id=pair.a.ledger_id,
                name="Owned",
                direction_scope="both",
            )
            extra = uuid4()
            connection.execute(
                insert(Category).values(
                    id=extra,
                    ledger_id=pair.a.ledger_id,
                    name="Extra",
                    direction_scope="both",
                )
            )
        before = pair_rows(provisioning_engine, pair)
        try:
            with pytest.raises(IntegrityError):
                scenario.cleanup()
            assert pair_rows(provisioning_engine, pair) == before
        finally:
            with provisioning_engine.begin() as connection:
                connection.execute(delete(Category).where(Category.id == extra))
        scenario.cleanup()
        assert pair_rows(provisioning_engine, pair) == [[], [], [], []]


def test_partial_setup_and_missing_rows_cleanup(
    tenant_scenario: ScenarioFactory,
    provisioning_engine: Engine,
) -> None:
    with tenant_scenario() as other:
        untouched = other.commit_pair()
        before = pair_rows(provisioning_engine, untouched)
        with pytest.raises(RuntimeError), tenant_scenario() as scenario:
            partial = scenario.commit_pair()
            with pytest.raises(RuntimeError), provisioning_engine.begin() as connection:
                rolled_back = scenario.insert_user(
                    connection, subject="rolled-back-" + str(uuid4())
                )
                raise RuntimeError("Rollback batch")
            scenario.commit_membership_removal(
                user_id=partial.a.user_id, ledger_id=partial.a.ledger_id
            )
            raise RuntimeError("Partial setup")
        assert pair_rows(provisioning_engine, partial) == [[], [], [], []]
        assert pair_rows(provisioning_engine, untouched) == before
        with provisioning_engine.connect() as connection:
            assert (
                connection.scalar(select(User.id).where(User.id == rolled_back)) is None
            )


def test_membership_mutations_target_one_owned_pair(
    tenant_scenario: ScenarioFactory,
    provisioning_engine: Engine,
) -> None:
    with tenant_scenario() as scenario, tenant_scenario() as other:
        pair = scenario.commit_pair(shared_roles=("viewer", "editor"))
        untouched = other.commit_pair()
        before = pair_rows(provisioning_engine, untouched)
        assert pair.shared_ledger_id is not None
        scenario.commit_role_change(
            user_id=pair.a.user_id, ledger_id=pair.shared_ledger_id, role="editor"
        )
        rows = pair_rows(provisioning_engine, pair)[2]
        assert {(row.ledger_id, row.user_id, row.role) for row in rows} == {
            (pair.a.ledger_id, pair.a.user_id, "owner"),
            (pair.b.ledger_id, pair.b.user_id, "owner"),
            (pair.shared_ledger_id, pair.a.user_id, "editor"),
            (pair.shared_ledger_id, pair.b.user_id, "editor"),
        }
        with pytest.raises(ValueError):
            scenario.commit_role_change(
                user_id=untouched.a.user_id,
                ledger_id=untouched.a.ledger_id,
                role="viewer",
            )
        scenario.commit_membership_removal(
            user_id=pair.a.user_id, ledger_id=pair.shared_ledger_id
        )
        for operation in (
            scenario.commit_role_change,
            scenario.commit_membership_removal,
        ):
            kwargs: dict[str, Any] = {
                "user_id": pair.a.user_id,
                "ledger_id": pair.shared_ledger_id,
            }
            if operation == scenario.commit_role_change:
                kwargs["role"] = "owner"
            with pytest.raises(ValueError):
                operation(**kwargs)
        assert pair_rows(provisioning_engine, untouched) == before

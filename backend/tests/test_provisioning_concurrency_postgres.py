import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import ExitStack
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from conftest import SigningKey
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, insert, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from test_provisioning_postgres import counts

from app.auth.settings import AuthSettings
from app.categories import defaults as categories
from app.categories.defaults import seed_default_categories
from app.main import create_app
from app.models import Category, Ledger, LedgerMembership, User
from app.provisioning import http as boundary
from app.provisioning import service
from app.provisioning.service import provision_me
from app.provisioning.settings import ProvisioningSettings, make_engine


def wait_until(predicate: Callable[[], bool], seconds: float = 15) -> None:
    deadline = time.monotonic() + seconds
    while not predicate():
        if time.monotonic() >= deadline:
            pytest.fail("Bounded PostgreSQL concurrency observation failed")
        threading.Event().wait(0.01)


@pytest.fixture
def activity_label(monkeypatch: pytest.MonkeyPatch) -> str:
    prefix = "pei012-" + str(uuid4())
    original = Session.execute

    def execute(session: Session, statement: Any, *args: Any, **kwargs: Any) -> Any:
        if str(statement) == "SET LOCAL lock_timeout = '5s'":
            original(
                session,
                text("SELECT set_config('application_name', :label, true)"),
                {"label": prefix},
            )
            statement = text("SET LOCAL lock_timeout = '30s'")
        elif str(statement) == "SET LOCAL statement_timeout = '10s'":
            statement = text("SET LOCAL statement_timeout = '60s'")
        return original(session, statement, *args, **kwargs)

    monkeypatch.setattr(Session, "execute", execute)
    return prefix


def waiters(engine: Engine, label: str) -> int:
    # Fresh autocommit observations avoid transaction-local statistics snapshots.
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        return int(
            connection.scalar(
                text(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE application_name = :label AND wait_event_type = 'Lock' "
                    "AND cardinality(pg_blocking_pids(pid)) > 0"
                ),
                {"label": label},
            )
            or 0
        )


@pytest.fixture
def two_apps(
    auth_settings: AuthSettings,
    provisioning_settings: ProvisioningSettings,
    signing_keys: list[SigningKey],
    claims: dict[str, object],
    owned_rows: tuple[list[str], list[UUID]],
) -> Iterator[tuple[list[TestClient], dict[str, str]]]:
    claims["sub"] = owned_rows[0][0]
    claims["email"] = "shared@example.invalid"
    token = signing_keys[0].token(claims)
    with ExitStack() as stack:
        clients = [
            stack.enter_context(
                TestClient(
                    create_app(
                        auth_settings=auth_settings,
                        provisioning_settings=provisioning_settings,
                        auth_transport=httpx.MockTransport(
                            lambda _: httpx.Response(
                                200, json={"keys": [signing_keys[0].jwk()]}
                            )
                        ),
                    )
                )
            )
            for _ in range(2)
        ]
        for client in clients:
            assert client.portal is not None
            client.portal.call(client.app.state.identity_verifier.verify, token)  # type: ignore[attr-defined]
        yield clients, {"Authorization": "Bearer " + token}


def hold_first_seed(
    monkeypatch: pytest.MonkeyPatch, *, fail: bool = False
) -> tuple[threading.Event, threading.Event]:
    entered, release = threading.Event(), threading.Event()
    claim = threading.Lock()
    first = True

    def seed(**kwargs: Any) -> int:
        nonlocal first
        with claim:
            leader, first = first, False
        if leader:
            entered.set()
            if not release.wait(20):
                raise RuntimeError("Seed gate was not released")
            if fail:
                kwargs["session"].execute(
                    insert(Category).values(
                        ledger_id=kwargs["ledger_id"],
                        name="Partial",
                        direction_scope="both",
                    )
                )
                raise RuntimeError("Synthetic leader rollback")
        return seed_default_categories(**kwargs)

    monkeypatch.setattr(service, "seed_default_categories", seed)
    return entered, release


def assert_graph(engine: Engine, subject: str) -> None:
    assert counts(engine) == (1, 1, 1, 21)
    with engine.connect() as connection:
        user_id = connection.scalar(select(User.id).where(User.auth_subject == subject))
        owner = connection.execute(
            select(
                LedgerMembership.user_id,
                LedgerMembership.ledger_id,
                LedgerMembership.role,
            )
        ).one()
        assert owner.user_id == user_id and owner.role == "owner"
        assert (
            connection.scalar(
                select(func.count(func.distinct(func.lower(Category.name))))
            )
            == 21
        )
        assert set(connection.scalars(select(Category.ledger_id))) == {owner.ledger_id}
        unclassified = connection.execute(
            select(
                Category.direction_scope, Category.is_system, Category.is_active
            ).where(func.lower(Category.name) == "unclassified")
        ).one()
        assert tuple(unclassified) == ("both", True, True)


@pytest.mark.parametrize(
    "existing", [False, True], ids=["first-login", "existing-user"]
)
def test_twenty_requests_converge_across_apps(
    two_apps: tuple[list[TestClient], dict[str, str]],
    postgres_engine: Engine,
    owned_rows: tuple[list[str], list[UUID]],
    activity_label: str,
    monkeypatch: pytest.MonkeyPatch,
    existing: bool,
) -> None:
    clients, headers = two_apps
    subject = owned_rows[0][0]
    if existing:
        with postgres_engine.begin() as connection:
            connection.execute(insert(User).values(id=uuid4(), auth_subject=subject))
    entered, release = hold_first_seed(monkeypatch)
    with ThreadPoolExecutor(max_workers=20) as workers:
        responses = [workers.submit(clients[0].get, "/api/v1/me", headers=headers)]
        try:
            assert entered.wait(10)
            assert counts(postgres_engine) == (
                (1, 0, 0, 0) if existing else (0, 0, 0, 0)
            )
            responses.extend(
                workers.submit(clients[i % 2].get, "/api/v1/me", headers=headers)
                for i in range(1, 20)
            )
            wait_until(lambda: waiters(postgres_engine, activity_label) == 19)
            assert all(not result.done() for result in responses)
        finally:
            release.set()
        results = [result.result(timeout=20) for result in responses]
    assert len(results) == 20 and all(result.status_code == 200 for result in results)
    assert len({result.content for result in results}) == 1
    assert_graph(postgres_engine, subject)


def test_failed_leader_rolls_back_and_waiter_completes(
    two_apps: tuple[list[TestClient], dict[str, str]],
    postgres_engine: Engine,
    owned_rows: tuple[list[str], list[UUID]],
    activity_label: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clients, headers = two_apps
    entered, release = hold_first_seed(monkeypatch, fail=True)
    with ThreadPoolExecutor(max_workers=20) as workers:
        leader = workers.submit(clients[0].get, "/api/v1/me", headers=headers)
        followers: list[Future[httpx.Response]] = []
        try:
            assert entered.wait(10)
            followers = [
                workers.submit(clients[i % 2].get, "/api/v1/me", headers=headers)
                for i in range(1, 20)
            ]
            wait_until(lambda: waiters(postgres_engine, activity_label) == 19)
            assert counts(postgres_engine) == (0, 0, 0, 0)
        finally:
            release.set()
        assert leader.result(timeout=20).status_code == 500
        results = [result.result(timeout=20) for result in followers]
    assert all(result.status_code == 200 for result in results)
    assert len({result.content for result in results}) == 1
    assert_graph(postgres_engine, owned_rows[0][0])


@pytest.mark.parametrize("fail_first", [False, True])
def test_different_subject_commits_while_first_is_blocked(
    two_apps: tuple[list[TestClient], dict[str, str]],
    postgres_engine: Engine,
    owned_rows: tuple[list[str], list[UUID]],
    signing_keys: list[SigningKey],
    claims: dict[str, object],
    activity_label: str,
    monkeypatch: pytest.MonkeyPatch,
    fail_first: bool,
) -> None:
    clients, headers = two_apps
    other_subject = str(uuid4())
    owned_rows[0].append(other_subject)
    other_headers = {
        "Authorization": "Bearer "
        + signing_keys[0].token({**claims, "sub": other_subject})
    }
    entered, release = hold_first_seed(monkeypatch, fail=fail_first)
    with ThreadPoolExecutor(max_workers=2) as workers:
        leader = workers.submit(clients[0].get, "/api/v1/me", headers=headers)
        try:
            assert entered.wait(10)
            assert counts(postgres_engine) == (0, 0, 0, 0)
            other = workers.submit(
                clients[1].get, "/api/v1/me", headers=other_headers
            ).result(timeout=10)
            assert other.status_code == 200 and not leader.done()
            assert counts(postgres_engine) == (1, 1, 1, 21)
        finally:
            release.set()
        first = leader.result(timeout=20)
    assert first.status_code == (500 if fail_first else 200)
    if not fail_first:
        assert first.json()["user"]["id"] != other.json()["user"]["id"]
        assert first.json()["ledgers"][0]["id"] != other.json()["ledgers"][0]["id"]
        assert counts(postgres_engine) == (2, 2, 2, 42)
    else:
        assert counts(postgres_engine) == (1, 1, 1, 21)


@pytest.mark.parametrize("failed_leader", [False, True])
def test_twenty_seed_calls_are_duplicate_free(
    provisioning_engine: Engine,
    provisioning_settings: ProvisioningSettings,
    postgres_engine: Engine,
    owned_rows: tuple[list[str], list[UUID]],
    activity_label: str,
    monkeypatch: pytest.MonkeyPatch,
    failed_leader: bool,
) -> None:
    user_id, ledger_id = uuid4(), uuid4()
    with postgres_engine.begin() as connection:
        connection.execute(
            insert(User).values(id=user_id, auth_subject=owned_rows[0][0])
        )
        connection.execute(
            insert(Ledger).values(id=ledger_id, name="Personal", timezone="UTC")
        )
        connection.execute(
            insert(LedgerMembership).values(
                user_id=user_id, ledger_id=ledger_id, role="owner"
            )
        )
    entered, release = threading.Event(), threading.Event()
    first, claim = True, threading.Lock()
    original = categories._owner_ledger

    def owner(**kwargs: Any) -> None:
        nonlocal first
        original(**kwargs)
        with claim:
            leader, first = first, False
        if leader:
            entered.set()
            assert release.wait(20)
            if failed_leader:
                kwargs["session"].execute(
                    insert(Category).values(
                        ledger_id=ledger_id, name="Partial", direction_scope="both"
                    )
                )
                raise RuntimeError("Synthetic seed rollback")

    monkeypatch.setattr(categories, "_owner_ledger", owner)
    second_engine = make_engine(provisioning_settings)

    def seed(index: int) -> int:
        with (
            Session(provisioning_engine if index % 2 else second_engine) as session,
            session.begin(),
        ):
            session.execute(text("SET LOCAL lock_timeout = '5s'"))
            session.execute(text("SET LOCAL statement_timeout = '10s'"))
            return seed_default_categories(
                session=session, user_id=user_id, ledger_id=ledger_id
            )

    try:
        with ThreadPoolExecutor(max_workers=20) as workers:
            leader = workers.submit(seed, 0)
            followers: list[Future[int]] = []
            try:
                assert entered.wait(10)
                followers = [workers.submit(seed, i) for i in range(1, 20)]
                wait_until(lambda: waiters(postgres_engine, activity_label) == 19)
            finally:
                release.set()
            if failed_leader:
                with pytest.raises(RuntimeError):
                    leader.result(timeout=20)
                inserted = [result.result(timeout=20) for result in followers]
            else:
                inserted = [
                    leader.result(timeout=20),
                    *(result.result(timeout=20) for result in followers),
                ]
            assert sum(inserted) == 21
            with postgres_engine.connect() as connection:
                before = set(connection.scalars(select(Category.id)))
            assert all(result == 0 for result in workers.map(seed, range(20)))
            with postgres_engine.connect() as connection:
                assert set(connection.scalars(select(Category.id))) == before
        assert_graph(postgres_engine, owned_rows[0][0])
    finally:
        second_engine.dispose()


def test_case_insensitive_category_index_arbitrates_concurrent_insert(
    postgres_engine: Engine, owned_rows: tuple[list[str], list[UUID]]
) -> None:
    ledger_id, other_id = uuid4(), uuid4()
    owned_rows[1].extend([ledger_id, other_id])
    with postgres_engine.begin() as connection:
        for candidate in [ledger_id, other_id]:
            connection.execute(
                insert(Ledger).values(id=candidate, name="Personal", timezone="UTC")
            )
    label = "pei012-" + str(uuid4())
    with postgres_engine.connect() as leader:
        transaction = leader.begin()
        leader.execute(
            insert(Category).values(
                ledger_id=ledger_id, name="Food", direction_scope="outflow"
            )
        )

        def follower() -> str | None:
            try:
                with postgres_engine.begin() as connection:
                    connection.execute(
                        text("SELECT set_config('application_name', :label, true)"),
                        {"label": label},
                    )
                    connection.execute(
                        insert(Category).values(
                            ledger_id=ledger_id,
                            name="FOOD",
                            direction_scope="inflow",
                            is_active=False,
                        )
                    )
            except DBAPIError as error:
                return str(getattr(error.orig, "sqlstate", None))
            return None

        with ThreadPoolExecutor(max_workers=1) as workers:
            result = workers.submit(follower)
            try:
                wait_until(lambda: waiters(postgres_engine, label) == 1)
            finally:
                transaction.commit()
            assert result.result(timeout=10) == "23505"
    with postgres_engine.begin() as connection:
        connection.execute(
            insert(Category).values(
                ledger_id=other_id, name="FOOD", direction_scope="both"
            )
        )
        assert connection.scalar(select(func.count()).select_from(Category)) == 2


def test_concurrent_metadata_follows_user_lock_order(
    two_apps: tuple[list[TestClient], dict[str, str]],
    postgres_engine: Engine,
    owned_rows: tuple[list[str], list[UUID]],
    signing_keys: list[SigningKey],
    claims: dict[str, object],
    activity_label: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clients, headers = two_apps
    original_body = clients[0].get("/api/v1/me", headers=headers).json()
    entered, release = threading.Event(), threading.Event()
    real_check = categories.check_system_fallback_category

    def check(**kwargs: Any) -> None:
        if not entered.is_set():
            entered.set()
            if not release.wait(10):
                raise RuntimeError("System check gate was not released")
        real_check(**kwargs)

    monkeypatch.setattr(service, "check_system_fallback_category", check)
    first_headers = {
        "Authorization": "Bearer "
        + signing_keys[0].token(
            {
                **claims,
                "email": "first@example.invalid",
                "user_metadata": {"full_name": "First"},
            }
        )
    }
    second_headers = {
        "Authorization": "Bearer "
        + signing_keys[0].token(
            {
                **claims,
                "email": "second@example.invalid",
                "user_metadata": {"full_name": "Second"},
            }
        )
    }
    with ThreadPoolExecutor(max_workers=2) as workers:
        first = workers.submit(clients[0].get, "/api/v1/me", headers=first_headers)
        try:
            assert entered.wait(10)
            second = workers.submit(
                clients[1].get, "/api/v1/me", headers=second_headers
            )
            wait_until(lambda: waiters(postgres_engine, activity_label) == 1)
            with postgres_engine.connect() as connection:
                second_transaction_started = connection.scalar(
                    text(
                        "SELECT xact_start FROM pg_stat_activity "
                        "WHERE application_name=:label AND wait_event_type='Lock'"
                    ),
                    {"label": activity_label},
                )
        finally:
            release.set()
        assert first.result(timeout=20).json()["user"]["display_name"] == "First"
        assert second.result(timeout=20).json()["user"]["display_name"] == "Second"
    with postgres_engine.connect() as connection:
        row = connection.execute(
            select(User.email, User.display_name, User.updated_at)
        ).one()
        assert row.email == "second@example.invalid" and row.display_name == "Second"
        assert row.updated_at > second_transaction_started
    final_body = clients[0].get("/api/v1/me", headers=second_headers).json()
    assert final_body["user"]["id"] == original_body["user"]["id"]
    assert final_body["ledgers"] == original_body["ledgers"]


def test_real_statement_timeout_rolls_back(
    two_apps: tuple[list[TestClient], dict[str, str]],
    postgres_engine: Engine,
    owned_rows: tuple[list[str], list[UUID]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clients, headers = two_apps
    states: list[str] = []

    def timeout(**kwargs: Any) -> int:
        inserted = seed_default_categories(**kwargs)
        session = kwargs["session"]
        assert inserted == 21
        assert session.scalar(text("SHOW lock_timeout")) == "5s"
        assert session.scalar(text("SHOW statement_timeout")) == "10s"
        session.execute(text("SET LOCAL statement_timeout = '100ms'"))
        try:
            session.execute(text("SELECT pg_sleep(60)"))
        except DBAPIError as error:
            states.append(str(getattr(error.orig, "sqlstate", None)))
            raise
        pytest.fail("PostgreSQL must cancel the long statement")

    with monkeypatch.context() as patch:
        patch.setattr(service, "seed_default_categories", timeout)
        response = clients[0].get("/api/v1/me", headers=headers)
    assert response.status_code == 503 and response.headers["retry-after"] == "1"
    assert states == ["57014"] and counts(postgres_engine) == (0, 0, 0, 0)
    assert clients[0].get("/api/v1/me", headers=headers).status_code == 200
    assert_graph(postgres_engine, owned_rows[0][0])


def test_real_lock_timeout_is_retryable_and_atomic(
    two_apps: tuple[list[TestClient], dict[str, str]],
    postgres_engine: Engine,
    owned_rows: tuple[list[str], list[UUID]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clients, headers = two_apps
    user_id = uuid4()
    with postgres_engine.begin() as connection:
        connection.execute(
            insert(User).values(id=user_id, auth_subject=owned_rows[0][0])
        )
    label = "pei012-" + str(uuid4())
    original = Session.execute
    states: list[str] = []

    def execute(session: Session, statement: Any, *args: Any, **kwargs: Any) -> Any:
        if str(statement) == "SET LOCAL lock_timeout = '5s'":
            original(session, statement)
            assert session.scalar(text("SHOW lock_timeout")) == "5s"
            original(
                session,
                text("SELECT set_config('application_name', :label, true)"),
                {"label": label},
            )
            statement = text("SET LOCAL lock_timeout = '500ms'")
        try:
            return original(session, statement, *args, **kwargs)
        except DBAPIError as error:
            states.append(str(getattr(error.orig, "sqlstate", None)))
            raise

    with postgres_engine.connect() as holder, holder.begin():
        holder.execute(select(User.id).where(User.id == user_id).with_for_update())
        with (
            monkeypatch.context() as patch,
            ThreadPoolExecutor(max_workers=1) as workers,
        ):
            patch.setattr(Session, "execute", execute)
            request = workers.submit(clients[0].get, "/api/v1/me", headers=headers)
            wait_until(lambda: waiters(postgres_engine, label) == 1)
            response = request.result(timeout=10)
        assert response.status_code == 503 and states == ["55P03"]
        assert counts(postgres_engine) == (1, 0, 0, 0)
    assert clients[0].get("/api/v1/me", headers=headers).status_code == 200
    assert_graph(postgres_engine, owned_rows[0][0])


def test_http_cancellation_cannot_leave_partial_graph(
    two_apps: tuple[list[TestClient], dict[str, str]],
    postgres_engine: Engine,
    owned_rows: tuple[list[str], list[UUID]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clients, headers = two_apps
    client = clients[0]
    entered, release = hold_first_seed(monkeypatch)
    finished = threading.Event()
    original = provision_me

    def operation(**kwargs: Any) -> Any:
        try:
            return original(**kwargs)
        finally:
            finished.set()

    monkeypatch.setattr(boundary, "provision_me", operation)

    async def request() -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=client.app), base_url="http://testserver"
        ) as outbound:
            await outbound.get("/api/v1/me", headers=headers)

    assert client.portal is not None
    caller = client.portal.start_task_soon(request)
    try:
        assert entered.wait(10)
        assert counts(postgres_engine) == (0, 0, 0, 0)
        caller.cancel()
    finally:
        release.set()
    assert finished.wait(10)
    assert counts(postgres_engine) in {(0, 0, 0, 0), (1, 1, 1, 21)}
    assert clients[1].get("/api/v1/me", headers=headers).status_code == 200
    assert_graph(postgres_engine, owned_rows[0][0])

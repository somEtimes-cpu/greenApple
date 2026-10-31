from collections.abc import Callable, Collection, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import partial
from typing import Literal, TypeVar, cast
from urllib.parse import quote
from uuid import UUID, uuid4

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import (
    Connection,
    Engine,
    delete,
    event,
    insert,
    inspect,
    select,
    tuple_,
    update,
)
from sqlalchemy.engine import ExceptionContext, ExecutionContext, RootTransaction
from sqlalchemy.sql.elements import (
    ReleaseSavepointClause,
    RollbackToSavepointClause,
    SavepointClause,
)

from app.auth.identity import ExternalIdentity, IdentityVerifier
from app.auth.ledger import Role
from app.models import Category, Ledger, LedgerMembership, Merchant, User
from app.provisioning.service import MeResponse


@dataclass(frozen=True, repr=False)
class Tenant:
    subject: str
    user_id: UUID
    ledger_id: UUID


@dataclass(frozen=True, repr=False)
class TenantPair:
    a: Tenant
    b: Tenant
    shared_ledger_id: UUID | None


_Key = TypeVar("_Key", UUID, tuple[UUID, UUID])


@dataclass(repr=False)
class _SetupFrame:
    name: str | None
    undo: list[Callable[[], None]] = field(default_factory=list)
    failed: bool = False


@dataclass(repr=False)
class _SetupTransaction:
    transaction: RootTransaction
    frames: list[_SetupFrame] = field(default_factory=lambda: [_SetupFrame(None)])
    outcome: Literal["commit", "rollback"] | None = None
    end_failed: bool = False


class TenantScenario:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self._namespace = uuid4()
        self._users: set[UUID] = set()
        self._ledgers: set[UUID] = set()
        self._categories: set[UUID] = set()
        self._memberships: set[tuple[UUID, UUID]] = set()
        self._reserved_subjects: set[str] = set()
        self._transactions: dict[Connection, _SetupTransaction] = {}
        self._listeners: list[tuple[str, Callable[..., None]]] = [
            ("commit", self._commit_setup),
            ("rollback", self._rollback_setup),
            ("after_cursor_execute", self._savepoint_finished),
            ("handle_error", self._setup_error),
        ]
        for name, callback in self._listeners:
            event.listen(engine, name, callback)

    def _close(self) -> None:
        for name, callback in self._listeners:
            event.remove(self.engine, name, callback)
        self._listeners.clear()

    def _settle_setup(self) -> None:
        for connection, setup in list(self._transactions.items()):
            if setup.transaction.is_active:
                continue
            if not any(frame.undo for frame in setup.frames):
                del self._transactions[connection]
                continue
            # Core commit/rollback events announce an attempt, not completion.
            # Never authorize cleanup from an active or failed end operation.
            if (
                setup.outcome is None
                or setup.end_failed
                or connection.get_transaction() is setup.transaction
            ):
                raise ValueError("Setup transaction outcome unavailable")
            if setup.outcome == "rollback":
                for frame in reversed(setup.frames):
                    for undo in reversed(frame.undo):
                        undo()
            del self._transactions[connection]

    def _require_setup_finished(self) -> None:
        self._settle_setup()
        if any(
            frame.undo
            for setup in self._transactions.values()
            for frame in setup.frames
        ):
            raise ValueError("Setup transactions must finish before ownership use")

    def _setup_for(self, connection: Connection) -> _SetupTransaction:
        self._settle_setup()
        transaction = connection.get_transaction()
        if transaction is None:
            raise ValueError("Setup requires an active transaction")
        if connection not in self._transactions:
            self._transactions[connection] = _SetupTransaction(transaction)
        return self._transactions[connection]

    def _commit_setup(self, connection: Connection) -> None:
        if setup := self._transactions.get(connection):
            setup.outcome = "commit"
            setup.end_failed = connection.invalidated or any(
                frame.failed for frame in setup.frames
            )

    def _rollback_setup(self, connection: Connection) -> None:
        if setup := self._transactions.get(connection):
            setup.outcome = "rollback"
            setup.end_failed = connection.invalidated

    def _setup_error(self, context: ExceptionContext) -> None:
        if context.connection is not None:
            if setup := self._transactions.get(context.connection):
                setup.frames[-1].failed = True
                if setup.outcome is not None:
                    setup.end_failed = True

    def _savepoint_finished(
        self,
        connection: Connection,
        cursor: object,
        statement: str,
        parameters: object,
        context: ExecutionContext,
        executemany: bool,
    ) -> None:
        clause = context.compiled.statement if context.compiled is not None else None
        if not isinstance(
            clause, (SavepointClause, ReleaseSavepointClause, RollbackToSavepointClause)
        ):
            return
        try:
            setup = self._setup_for(connection)
        except ValueError:
            # Fail closed at this scenario's ownership operations, not inside
            # another scenario's successful SQL on their shared test engine.
            return
        if isinstance(clause, SavepointClause):
            setup.frames.append(_SetupFrame(clause.ident))
            return
        index = next(
            i for i, frame in enumerate(setup.frames) if frame.name == clause.ident
        )
        frames = setup.frames[index:]
        if isinstance(clause, RollbackToSavepointClause):
            for frame in reversed(frames):
                for undo in reversed(frame.undo):
                    undo()
        else:
            for frame in frames:
                setup.frames[index - 1].undo.extend(frame.undo)
                setup.frames[index - 1].failed |= frame.failed
        del setup.frames[index:]

    def _register(self, connection: Connection, registry: set[_Key], key: _Key) -> None:
        setup = self._setup_for(connection)
        if key not in registry:
            registry.add(key)
            setup.frames[-1].undo.append(partial(registry.discard, key))

    def _new_subject(self, label: str) -> str:
        return f"synthetic-{self._namespace}-{uuid4()}-{label}"

    def _require_transaction(self, connection: Connection) -> None:
        if connection.engine is not self.engine or not connection.in_transaction():
            raise ValueError(
                "Setup requires an active transaction on the scenario engine"
            )
        setup = self._setup_for(connection)
        if connection.get_nested_transaction() is not None and len(setup.frames) == 1:
            raise ValueError("Setup savepoint was not tracked")

    def insert_user(
        self,
        connection: Connection,
        *,
        subject: str,
        email: str | None = None,
        display_name: str | None = None,
    ) -> UUID:
        self._require_transaction(connection)
        key = uuid4()
        connection.execute(
            insert(User).values(
                id=key, auth_subject=subject, email=email, display_name=display_name
            )
        )
        self._register(connection, self._users, key)
        return key

    def insert_ledger(
        self,
        connection: Connection,
        *,
        name: str = "Personal",
        timezone: str = "UTC",
        base_currency: str = "USD",
    ) -> UUID:
        self._require_transaction(connection)
        key = uuid4()
        connection.execute(
            insert(Ledger).values(
                id=key, name=name, timezone=timezone, base_currency=base_currency
            )
        )
        self._register(connection, self._ledgers, key)
        return key

    def insert_membership(
        self,
        connection: Connection,
        *,
        user_id: UUID,
        ledger_id: UUID,
        role: Role,
    ) -> None:
        self._require_transaction(connection)
        if user_id not in self._users and ledger_id not in self._ledgers:
            raise ValueError("Membership requires an owned endpoint")
        connection.execute(
            insert(LedgerMembership).values(
                user_id=user_id, ledger_id=ledger_id, role=role
            )
        )
        self._register(connection, self._memberships, (ledger_id, user_id))

    def insert_category(
        self,
        connection: Connection,
        *,
        ledger_id: UUID,
        name: str,
        direction_scope: Literal["outflow", "inflow", "both"],
        is_active: bool = True,
        is_system: bool = False,
        sort_order: int = 0,
    ) -> UUID:
        self._require_transaction(connection)
        if ledger_id not in self._ledgers:
            raise ValueError("Category requires an owned ledger")
        key = uuid4()
        connection.execute(
            insert(Category).values(
                id=key,
                ledger_id=ledger_id,
                name=name,
                direction_scope=direction_scope,
                is_active=is_active,
                is_system=is_system,
                sort_order=sort_order,
            )
        )
        self._register(connection, self._categories, key)
        return key

    def commit_pair(
        self,
        *,
        shared_roles: tuple[Role, Role] | None = None,
        email: str | None = "same@example.invalid",
        display_name: str | None = "Same",
        ledger_name: str = "Personal",
    ) -> TenantPair:
        with self.engine.begin() as connection:
            actors = []
            for label in ("A", "B"):
                subject = self._new_subject(label)
                user = self.insert_user(
                    connection, subject=subject, email=email, display_name=display_name
                )
                ledger = self.insert_ledger(connection, name=ledger_name)
                self.insert_membership(
                    connection, user_id=user, ledger_id=ledger, role="owner"
                )
                actors.append(Tenant(subject, user, ledger))
            shared = None
            if shared_roles is not None:
                shared = self.insert_ledger(connection, name=ledger_name)
                for actor, role in zip(actors, shared_roles, strict=True):
                    self.insert_membership(
                        connection, user_id=actor.user_id, ledger_id=shared, role=role
                    )
            pair = TenantPair(actors[0], actors[1], shared)
        return pair

    @contextmanager
    def reserve_personal_provisioning(self) -> Iterator[str]:
        subject = self._new_subject("me")
        with self.engine.connect() as observer:
            if observer.scalar(select(User.id).where(User.auth_subject == subject)):
                raise ValueError("Reserved subject already exists")
        self._reserved_subjects.add(subject)
        try:
            try:
                yield subject
            except BaseException:
                try:
                    self._capture_reserved(subject)
                except Exception:
                    # Keep the primary failure, without a payload-bearing
                    # secondary cause. Ambiguous graphs are never adopted.
                    pass
                raise
            else:
                self._capture_reserved(subject)
        finally:
            self._reserved_subjects.discard(subject)

    def commit_personal_via_me(
        self, client: TestClient, *, token_for: Callable[..., str]
    ) -> Tenant:
        client_engine = cast(
            Engine, cast(FastAPI, client.app).state.provisioning_engine
        )
        if client_engine.url != self.engine.url:
            raise ValueError("Client and scenario must use the same database")
        with self.reserve_personal_provisioning() as subject:
            result: MeResponse | None = None
            try:
                response = client.get(
                    "/api/v1/me", headers=auth_headers(token_for(subject=subject))
                )
                assert_valid_access(response, expected_status=200)
                assert response.headers.get("cache-control") == "no-store"
                result = MeResponse.model_validate_json(response.content)
            except ValidationError:
                # Reconcile first; report outside the payload-bearing exception.
                pass
            if result is None:
                raise AssertionError("Invalid provisioning response") from None
        with self.engine.connect() as observer:
            user_id = observer.scalar(
                select(User.id).where(User.auth_subject == subject)
            )
        if (
            user_id != result.user.id
            or len(result.ledgers) != 1
            or (result.ledgers[0].id, result.user.id) not in self._memberships
        ):
            raise ValueError("Response does not match observed provisioning")
        return Tenant(subject, result.user.id, result.ledgers[0].id)

    def _capture_reserved(self, subject: str) -> Tenant | None:
        if subject not in self._reserved_subjects:
            raise ValueError("Subject is not reserved")
        with self.engine.connect() as observer:
            user_id = observer.scalar(
                select(User.id).where(User.auth_subject == subject)
            )
            if user_id is None:
                return None
            memberships = observer.execute(
                select(LedgerMembership.ledger_id, LedgerMembership.role).where(
                    LedgerMembership.user_id == user_id
                )
            ).all()
            if len(memberships) != 1 or memberships[0].role != "owner":
                raise ValueError("Ambiguous provisioning ownership")
            ledger_id = memberships[0].ledger_id
            if observer.scalar(
                select(Ledger.id).where(Ledger.id == ledger_id)
            ) is None or observer.scalars(
                select(LedgerMembership.user_id).where(
                    LedgerMembership.ledger_id == ledger_id
                )
            ).all() != [user_id]:
                raise ValueError("Ambiguous provisioning ownership")
            category_ids = observer.scalars(
                select(Category.id).where(Category.ledger_id == ledger_id)
            ).all()
        self._users.add(user_id)
        self._ledgers.add(ledger_id)
        self._memberships.add((ledger_id, user_id))
        self._categories.update(category_ids)
        return Tenant(subject, user_id, ledger_id)

    def _require_owned_pair(self, user_id: UUID, ledger_id: UUID) -> None:
        self._require_setup_finished()
        if (ledger_id, user_id) not in self._memberships:
            raise ValueError("Membership is not scenario-owned")

    def commit_role_change(self, *, user_id: UUID, ledger_id: UUID, role: Role) -> None:
        self._require_owned_pair(user_id, ledger_id)
        with self.engine.begin() as connection:
            result = connection.execute(
                update(LedgerMembership)
                .where(
                    LedgerMembership.user_id == user_id,
                    LedgerMembership.ledger_id == ledger_id,
                )
                .values(role=role)
            )
            if result.rowcount != 1:
                raise ValueError("Expected one owned membership")

    def commit_membership_removal(self, *, user_id: UUID, ledger_id: UUID) -> None:
        self._require_owned_pair(user_id, ledger_id)
        with self.engine.begin() as connection:
            result = connection.execute(
                delete(LedgerMembership).where(
                    LedgerMembership.user_id == user_id,
                    LedgerMembership.ledger_id == ledger_id,
                )
            )
            if result.rowcount != 1:
                raise ValueError("Expected one owned membership")
        self._memberships.discard((ledger_id, user_id))

    def cleanup(self) -> None:
        self._require_setup_finished()
        with self.engine.begin() as connection:
            if self._categories:
                connection.execute(
                    delete(Category).where(Category.id.in_(self._categories))
                )
            if self._memberships:
                connection.execute(
                    delete(LedgerMembership).where(
                        tuple_(
                            LedgerMembership.ledger_id, LedgerMembership.user_id
                        ).in_(self._memberships)
                    )
                )
            if self._ledgers:
                if inspect(connection).has_table("merchants"):
                    connection.execute(
                        delete(Merchant).where(Merchant.ledger_id.in_(self._ledgers))
                    )
                connection.execute(delete(Ledger).where(Ledger.id.in_(self._ledgers)))
            if self._users:
                connection.execute(delete(User).where(User.id.in_(self._users)))
        self._categories.clear()
        self._memberships.clear()
        self._ledgers.clear()
        self._users.clear()


def auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": "Bearer " + token}


def ledger_path(
    ledger_id: UUID | str, suffix: str, *, prefix: str = "/api/v1/ledgers"
) -> str:
    return f"{prefix}/{quote(str(ledger_id), safe='')}/{suffix}"


def verify_token(client: TestClient, *, token: str) -> ExternalIdentity:
    if client.portal is None:
        raise ValueError("Client lifespan is not running")
    verifier = cast(IdentityVerifier, cast(FastAPI, client.app).state.identity_verifier)
    return client.portal.call(verifier.verify, token)


def assert_valid_access(response: httpx.Response, *, expected_status: int) -> None:
    if (
        not 200 <= expected_status < 300
        or response.status_code != expected_status
        or "www-authenticate" in response.headers
    ):
        raise AssertionError("Success response contract mismatch")


def assert_api_error(
    response: httpx.Response,
    *,
    status: int,
    code: str,
    message: str,
    challenge: str | None = None,
    retry_after: str | None = None,
) -> None:
    try:
        body = response.json()
    except ValueError:
        raise AssertionError("Error response JSON mismatch") from None
    if (
        response.status_code != status
        or body != {"error": {"code": code, "message": message, "details": {}}}
        or response.headers.get("content-type", "").split(";")[0].strip().lower()
        != "application/json"
        or response.headers.get("cache-control") != "no-store"
        or response.headers.get("www-authenticate") != challenge
        or response.headers.get("retry-after") != retry_after
    ):
        raise AssertionError("Error response contract mismatch")


def assert_private_not_found(response: httpx.Response) -> None:
    assert_api_error(response, status=404, code="not_found", message="Not found.")


def assert_insufficient_role(response: httpx.Response) -> None:
    assert_api_error(
        response,
        status=403,
        code="insufficient_ledger_role",
        message="Insufficient ledger permission.",
    )


def assert_same_private_not_found(
    foreign: httpx.Response, missing: httpx.Response
) -> None:
    assert_private_not_found(foreign)
    assert_private_not_found(missing)
    headers = ("content-type", "cache-control", "www-authenticate", "retry-after")
    if foreign.json() != missing.json() or any(
        foreign.headers.get(name) != missing.headers.get(name) for name in headers
    ):
        raise AssertionError("Private not-found equivalence mismatch")


def _uuid(value: UUID | str) -> UUID:
    return value if isinstance(value, UUID) else UUID(value.strip().lower())


def assert_exact_ids(
    actual: Iterable[UUID | str], *, expected: Collection[UUID | str]
) -> None:
    try:
        found = [_uuid(value) for value in actual]
        wanted = [_uuid(value) for value in expected]
    except ValueError:
        raise AssertionError("ID format mismatch") from None
    if (
        len(found) != len(wanted)
        or len(set(found)) != len(found)
        or set(found) != set(wanted)
    ):
        raise AssertionError("ID set or cardinality mismatch")


def _scalars(payload: object) -> Iterator[object]:
    if isinstance(payload, dict):
        for key, value in payload.items():
            yield from _scalars(key)
            yield from _scalars(value)
    elif isinstance(payload, list):
        for value in payload:
            yield from _scalars(value)
    else:
        yield payload


def assert_no_foreign_ids(payload: object, *, forbidden: Collection[UUID]) -> None:
    for value in _scalars(payload):
        if isinstance(value, (str, UUID)):
            try:
                key = _uuid(value)
            except ValueError:
                continue
            if key in forbidden:
                raise AssertionError("Forbidden scalar ID in response")


def assert_no_private_values(
    response: httpx.Response, *, forbidden: Collection[str]
) -> None:
    try:
        body = response.json()
    except ValueError:
        raise AssertionError("Privacy response JSON mismatch") from None
    values = [str(value) for value in _scalars(body)]
    values.extend(response.headers.keys())
    values.extend(response.headers.values())
    if any(secret and secret in value for secret in forbidden for value in values):
        raise AssertionError("Forbidden private value in response")

from dataclasses import dataclass
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy import Connection, Engine, delete, insert, tuple_, update

from app.auth.ledger import Role
from app.models import Category, Ledger, LedgerMembership, User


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


class TenantScenario:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self._namespace = uuid4()
        self._users: set[UUID] = set()
        self._ledgers: set[UUID] = set()
        self._categories: set[UUID] = set()
        self._memberships: set[tuple[UUID, UUID]] = set()

    def _new_subject(self, label: str) -> str:
        return f"synthetic-{self._namespace}-{uuid4()}-{label}"

    def _require_transaction(self, connection: Connection) -> None:
        if connection.engine is not self.engine or not connection.in_transaction():
            raise ValueError(
                "Setup requires an active transaction on the scenario engine"
            )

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
        self._users.add(key)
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
        self._ledgers.add(key)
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
        self._memberships.add((ledger_id, user_id))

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
        self._categories.add(key)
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

    def _require_owned_pair(self, user_id: UUID, ledger_id: UUID) -> None:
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

    def cleanup(self) -> None:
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
                connection.execute(delete(Ledger).where(Ledger.id.in_(self._ledgers)))
            if self._users:
                connection.execute(delete(User).where(User.id.in_(self._users)))
        self._categories.clear()
        self._memberships.clear()
        self._ledgers.clear()
        self._users.clear()

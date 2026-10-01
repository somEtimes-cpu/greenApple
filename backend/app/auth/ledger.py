from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from sqlalchemy import Connection, select
from sqlalchemy.exc import DBAPIError, TimeoutError
from sqlalchemy.orm import Session

from app.auth.identity import ExternalIdentity
from app.db.errors import database_unavailable
from app.models import Ledger, LedgerMembership, User

Role = Literal["owner", "editor", "viewer"]
_ROLE_RANK = {"viewer": 0, "editor": 1, "owner": 2}


class LedgerAccess(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")
    user_id: UUID
    ledger_id: UUID
    role: Role


class LedgerNotFound(Exception):
    """No accessible ledger matches the verified identity and target."""


class InsufficientLedgerRole(Exception):
    """An established membership does not meet the server requirement."""


class LedgerAuthorizationUnavailable(Exception):
    """Current authorization cannot be established."""


def _validate_minimum_role(minimum_role: Role) -> None:
    if minimum_role not in ("viewer", "editor", "owner"):
        raise ValueError("Invalid required ledger role")


def require_minimum_role(*, access: LedgerAccess, minimum_role: Role) -> None:
    _validate_minimum_role(minimum_role)
    if _ROLE_RANK[access.role] < _ROLE_RANK[minimum_role]:
        raise InsufficientLedgerRole


def require_ledger_access(
    *,
    identity: ExternalIdentity,
    ledger_id: UUID,
    minimum_role: Role,
    session: Session,
    trusted_issuer: str,
) -> LedgerAccess:
    if identity.issuer != trusted_issuer:
        raise ValueError("Identity verifier configuration mismatch")
    _validate_minimum_role(minimum_role)
    if session.in_transaction() or session.new or session.dirty or session.deleted:
        raise ValueError("Authorization requires an inactive, clean session")
    bind = session.get_bind()
    if isinstance(bind, Connection) and bind.in_transaction():
        raise ValueError("Authorization requires an inactive bound connection")
    try:
        with session.begin():
            try:
                connection = session.connection()
            except TimeoutError:
                raise LedgerAuthorizationUnavailable from None
            except DBAPIError as error:
                if database_unavailable(error, during_acquisition=True):
                    raise LedgerAuthorizationUnavailable from None
                raise
            # Driver SQL cannot autoflush ORM work or change pooled defaults.
            connection.exec_driver_sql(
                "SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ ONLY"
            )
            connection.exec_driver_sql("SET LOCAL lock_timeout = '5s'")
            connection.exec_driver_sql("SET LOCAL statement_timeout = '10s'")
            row = connection.execute(
                select(
                    User.id.label("user_id"),
                    LedgerMembership.ledger_id,
                    LedgerMembership.role,
                )
                .select_from(User)
                .join(LedgerMembership, LedgerMembership.user_id == User.id)
                .join(Ledger, Ledger.id == LedgerMembership.ledger_id)
                .where(
                    User.auth_subject == identity.subject,
                    LedgerMembership.ledger_id == ledger_id,
                )
            ).one_or_none()
            if row is None:
                raise LedgerNotFound
            access = LedgerAccess.model_validate(dict(row._mapping))
            require_minimum_role(access=access, minimum_role=minimum_role)
        # Nothing escapes until transaction completion has been confirmed.
        return access
    except DBAPIError as error:
        if database_unavailable(error):
            raise LedgerAuthorizationUnavailable from None
        raise

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.identity import ExternalIdentity, require_aal2
from app.db.transaction import db_transaction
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
    require_aal2_for_enrolled: bool = True,
) -> LedgerAccess:
    if identity.issuer != trusted_issuer:
        raise ValueError("Identity verifier configuration mismatch")
    _validate_minimum_role(minimum_role)
    with db_transaction(
        session=session,
        isolation="READ COMMITTED",
        read_only=True,
        unavailable=LedgerAuthorizationUnavailable,
        utc=False,
    ) as connection:
        row = connection.execute(
            select(
                User.id.label("user_id"),
                LedgerMembership.ledger_id,
                LedgerMembership.role,
                User.mfa_required,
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
        if require_aal2_for_enrolled and row.mfa_required:
            require_aal2(identity)
        access = LedgerAccess(
            user_id=row.user_id, ledger_id=row.ledger_id, role=row.role
        )
        require_minimum_role(access=access, minimum_role=minimum_role)
    # Nothing escapes until transaction completion has been confirmed.
    return access

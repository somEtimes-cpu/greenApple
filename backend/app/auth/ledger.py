from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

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


def require_minimum_role(*, access: LedgerAccess, minimum_role: Role) -> None:
    if minimum_role not in ("viewer", "editor", "owner"):
        raise ValueError("Invalid required ledger role")
    if _ROLE_RANK[access.role] < _ROLE_RANK[minimum_role]:
        raise InsufficientLedgerRole

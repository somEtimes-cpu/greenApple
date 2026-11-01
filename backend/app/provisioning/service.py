import re
from typing import Literal, cast
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError, TimeoutError
from sqlalchemy.orm import Session

from app.accounts.identity import require_active_account
from app.auth.identity import ExternalIdentity, require_aal2
from app.auth.ledger import Role
from app.categories.defaults import (
    check_system_fallback_category,
    seed_default_categories,
)
from app.db.errors import database_unavailable
from app.models import Ledger, LedgerMembership, User
from app.provisioning import ProvisioningStateConflict, ProvisioningUnavailable
from app.provisioning.settings import ProvisioningSettings, validate_timezone

ProvisioningOutcome = Literal["created", "completed", "existing"]


class MeUser(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")
    id: UUID
    email: str | None = Field(max_length=320)
    display_name: str | None = Field(max_length=255)


class MeLedger(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")
    id: UUID
    name: str = Field(min_length=1, max_length=120)
    role: Role
    base_currency: str = Field(pattern=r"^[A-Z]{3}$")
    timezone: str = Field(min_length=1, max_length=64)


class MeResponse(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")
    user: MeUser
    ledgers: list[MeLedger]


def _memberships(
    *, session: Session, user_id: UUID
) -> list[tuple[LedgerMembership, Ledger | None]]:
    return [
        (membership, ledger)
        for membership, ledger in session.execute(
            select(LedgerMembership, Ledger)
            .outerjoin(Ledger, Ledger.id == LedgerMembership.ledger_id)
            .where(LedgerMembership.user_id == user_id)
            .order_by(LedgerMembership.created_at, LedgerMembership.ledger_id)
        )
    ]


def _ledger_response(membership: LedgerMembership, ledger: Ledger | None) -> MeLedger:
    if ledger is None or membership.role not in {"owner", "editor", "viewer"}:
        raise ProvisioningStateConflict
    try:
        validate_timezone(ledger.timezone)
    except ValueError:
        raise ProvisioningStateConflict from None
    if re.fullmatch(r"[A-Z]{3}", ledger.base_currency) is None:
        raise ProvisioningStateConflict
    return MeLedger(
        id=ledger.id,
        name=ledger.name,
        role=cast(Role, membership.role),
        base_currency=ledger.base_currency,
        timezone=ledger.timezone,
    )


def provision_me(
    *,
    identity: ExternalIdentity,
    session: Session,
    settings: ProvisioningSettings,
    trusted_issuer: str,
    require_aal2_for_enrolled: bool = True,
) -> tuple[MeResponse, ProvisioningOutcome]:
    if identity.issuer != trusted_issuer:
        raise ValueError("Identity verifier configuration mismatch")
    outcome: ProvisioningOutcome = "existing"
    try:
        with session.begin():
            try:
                session.connection()
            except TimeoutError:
                raise ProvisioningUnavailable from None
            except DBAPIError as error:
                if database_unavailable(error, during_acquisition=True):
                    # Only acquisition recognizes unclassified driver failures.
                    raise ProvisioningUnavailable from None
                raise
            session.execute(text("SET LOCAL lock_timeout = '5s'"))
            session.execute(text("SET LOCAL statement_timeout = '10s'"))
            require_active_account(session, identity)
            inserted = session.execute(
                insert(User)
                .values(
                    id=uuid4(),
                    auth_subject=identity.subject,
                    email=identity.email,
                    display_name=identity.display_name,
                )
                .on_conflict_do_nothing(index_elements=[User.auth_subject])
                .returning(User.id)
            ).scalar_one_or_none()
            if inserted is not None:
                outcome = "created"
            # A separate READ COMMITTED statement sees the winning insertion.
            user = session.execute(
                select(User)
                .where(User.auth_subject == identity.subject)
                .with_for_update()
            ).scalar_one()
            if require_aal2_for_enrolled and user.mfa_required:
                require_aal2(identity)
            memberships = _memberships(session=session, user_id=user.id)
            for membership, ledger in memberships:
                _ledger_response(membership, ledger)
            if not memberships:
                ledger = Ledger(
                    id=uuid4(),
                    name="Personal",
                    timezone=settings.default_ledger_timezone,
                )
                session.add(ledger)
                session.flush()
                session.add(
                    LedgerMembership(user_id=user.id, ledger_id=ledger.id, role="owner")
                )
                session.flush()
                seed_default_categories(
                    session=session, user_id=user.id, ledger_id=ledger.id
                )
                if outcome != "created":
                    outcome = "completed"
            else:
                for membership, ledger in memberships:
                    assert ledger is not None
                    if membership.role != "owner":
                        continue
                    member_count = session.scalar(
                        select(func.count())
                        .select_from(LedgerMembership)
                        .where(LedgerMembership.ledger_id == ledger.id)
                    )
                    if len(memberships) == 1 and member_count == 1:
                        check_system_fallback_category(
                            session=session, user_id=user.id, ledger_id=ledger.id
                        )
                    else:
                        check_system_fallback_category(
                            session=session, user_id=user.id, ledger_id=ledger.id
                        )
            metadata = {
                key: value
                for key, value in (
                    ("email", identity.email),
                    ("display_name", identity.display_name),
                )
                if value is not None and value != getattr(user, key)
            }
            if metadata:
                session.execute(
                    update(User)
                    .where(User.id == user.id)
                    .values(**metadata, updated_at=func.statement_timestamp())
                )
            result = MeResponse(
                user=MeUser(
                    id=user.id, email=user.email, display_name=user.display_name
                ),
                ledgers=[
                    _ledger_response(membership, ledger)
                    for membership, ledger in _memberships(
                        session=session, user_id=user.id
                    )
                ],
            )
        return result, outcome
    except DBAPIError as error:
        if database_unavailable(error):
            raise ProvisioningUnavailable from None
        raise

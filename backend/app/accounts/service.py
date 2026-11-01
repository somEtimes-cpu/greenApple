"""Explicit whole-ledger erasure; ordinary financial writes retain void semantics."""

import hashlib
from datetime import UTC, datetime
from uuid import UUID, uuid5

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.accounts.identity import lock_account
from app.auth.identity import ExternalIdentity, require_aal2
from app.auth.ledger import InsufficientLedgerRole, LedgerAccess, LedgerNotFound
from app.db.base import Base
from app.db.transaction import db_transaction
from app.models import (
    AuditEvent,
    DeletionTombstone,
    EvidenceDeletion,
    EvidenceFile,
    Ledger,
    LedgerMembership,
    TransactionItem,
    User,
)
from app.storage import evidence_key


class AccountUnavailable(Exception):
    pass


class RecentAuthRequired(Exception):
    pass


class ConfirmationMismatch(Exception):
    pass


class LastOwner(Exception):
    pass


# Explicit aggregate map: the coverage test must change when a scoped table is added.
LEDGER_TABLES = (
    "suggestion_dismissals",
    "reimbursement_payments",
    "reimbursement_expenses",
    "transaction_relations",
    "transaction_evidence",
    "transaction_allocations",
    "transaction_items",
    "transactions",
    "decision_shadow_results",
    "transaction_proposals",
    "document_extractions",
    "evidence_files",
    "evidence_bundles",
    "reimbursement_groups",
    "merchant_item_mappings",
    "user_category_preferences",
    "correction_events",
    "monthly_targets",
    "payment_methods",
    "merchants",
    "categories",
    "audit_events",
    "ledger_memberships",
)
ACTOR_COLUMNS = (
    ("transactions", "created_by_user_id"),
    ("evidence_bundles", "created_by_user_id"),
    ("reimbursement_groups", "created_by_user_id"),
    ("transaction_relations", "created_by_user_id"),
    ("correction_events", "user_id"),
    ("user_category_preferences", "created_by_user_id"),
    ("audit_events", "user_id"),
)


def require_recent_auth(identity: ExternalIdentity) -> None:
    if identity.issued_at is None:
        raise RecentAuthRequired
    age = (datetime.now(UTC) - identity.issued_at).total_seconds()
    if not 0 <= age < 300:
        raise RecentAuthRequired


def _locked_ledger(session: Session, access: LedgerAccess) -> Ledger:
    ledger = session.scalar(
        select(Ledger).where(Ledger.id == access.ledger_id).with_for_update()
    )
    if ledger is None:
        raise LedgerNotFound
    return ledger


def _members(session: Session, ledger_id: UUID) -> dict[UUID, str]:
    return dict(
        session.execute(
            select(LedgerMembership.user_id, LedgerMembership.role)
            .where(LedgerMembership.ledger_id == ledger_id)
            .with_for_update()
        )
        .tuples()
        .all()
    )


def _check_member(
    members: dict[UUID, str], access: LedgerAccess, *, owner: bool
) -> None:
    role = members.get(access.user_id)
    if role is None:
        raise LedgerNotFound
    if owner and role != "owner":
        raise InsufficientLedgerRole


def _queue_evidence(session: Session, access: LedgerAccess) -> None:
    after: UUID | None = None
    while True:
        query = select(EvidenceFile).where(EvidenceFile.ledger_id == access.ledger_id)
        if after is not None:
            query = query.where(EvidenceFile.id > after)
        files = session.scalars(query.order_by(EvidenceFile.id).limit(100)).all()
        if not files:
            return
        # PDF pages after page one are recorded in the preprocessing manifest.
        manifests = dict(
            session.execute(
                select(AuditEvent.resource_id, AuditEvent.metadata_json).where(
                    AuditEvent.ledger_id == access.ledger_id,
                    AuditEvent.event_type == "evidence.preprocessed",
                    AuditEvent.id.in_(
                        [uuid5(file.id, "evidence.preprocessed") for file in files]
                    ),
                )
            )
            .tuples()
            .all()
        )
        keys: set[str] = set()
        for file in files:
            keys.update(
                key
                for key in (
                    file.original_storage_key,
                    file.archival_storage_key,
                    file.processing_storage_key,
                    file.thumbnail_storage_key,
                )
                if key is not None
            )
            pages = (manifests.get(file.id) or {}).get("additional_pages", [])
            if not isinstance(pages, list) or len(pages) > 19:
                raise AccountUnavailable
            keys.update(
                evidence_key(
                    access=access,
                    bundle_id=file.evidence_bundle_id,
                    file_id=file.id,
                    variant="processing",
                    page_number=number,
                )
                for number in range(2, len(pages) + 2)
            )
        if keys:
            session.execute(
                insert(EvidenceDeletion)
                .values(
                    [
                        {"key": key, "ledger_id": access.ledger_id}
                        for key in sorted(keys)
                    ]
                )
                .on_conflict_do_nothing(index_elements=[EvidenceDeletion.key])
            )
        after = files[-1].id
        for file in files:
            session.expunge(file)


def _erase_ledger(session: Session, access: LedgerAccess) -> None:
    _queue_evidence(session, access)
    counts: dict[str, int] = {}
    sources = Base.metadata.tables["transaction_item_sources"]
    result = session.execute(
        delete(sources).where(
            sources.c.transaction_item_id.in_(
                select(TransactionItem.id).where(
                    TransactionItem.ledger_id == access.ledger_id
                )
            )
        )
    )
    counts[sources.name] = result.rowcount
    for name in LEDGER_TABLES:
        table = Base.metadata.tables[name]
        result = session.execute(
            delete(table).where(table.c.ledger_id == access.ledger_id)
        )
        counts[name] = result.rowcount
    session.execute(delete(Ledger).where(Ledger.id == access.ledger_id))
    counts["ledgers"] = 1
    session.add(
        DeletionTombstone(
            ledger_hash=hashlib.sha256(str(access.ledger_id).encode()).hexdigest(),
            counts=counts,
        )
    )


def delete_ledger(
    *,
    session: Session,
    access: LedgerAccess,
    identity: ExternalIdentity,
    confirmation: str,
) -> list[UUID]:
    require_recent_auth(identity)
    with db_transaction(
        session=session,
        isolation="READ COMMITTED",
        read_only=False,
        unavailable=AccountUnavailable,
    ):
        ledger = _locked_ledger(session, access)
        _check_member(_members(session, access.ledger_id), access, owner=True)
        if confirmation != ledger.name:
            raise ConfirmationMismatch
        _erase_ledger(session, access)
    return [access.ledger_id]


def remove_member(
    *,
    session: Session,
    access: LedgerAccess,
    identity: ExternalIdentity,
    user_id: UUID,
) -> None:
    require_recent_auth(identity)
    with db_transaction(
        session=session,
        isolation="READ COMMITTED",
        read_only=False,
        unavailable=AccountUnavailable,
    ):
        _locked_ledger(session, access)
        members = _members(session, access.ledger_id)
        _check_member(members, access, owner=user_id != access.user_id)
        if user_id not in members:
            raise LedgerNotFound
        if members[user_id] == "owner" and list(members.values()).count("owner") == 1:
            raise LastOwner
        session.execute(
            delete(LedgerMembership).where(
                LedgerMembership.ledger_id == access.ledger_id,
                LedgerMembership.user_id == user_id,
            )
        )
        session.add(
            AuditEvent(
                ledger_id=access.ledger_id,
                user_id=access.user_id,
                event_type="ledger.member_removed",
                resource_type="ledger_membership",
                resource_id=None,
                metadata_json={"members_removed": 1},
            )
        )


def delete_my_data(
    *,
    session: Session,
    identity: ExternalIdentity,
    confirmation: str,
    require_aal2_for_enrolled: bool = True,
) -> list[UUID]:
    require_recent_auth(identity)
    if confirmation != "DELETE MY DATA":
        raise ConfirmationMismatch
    deleted: list[UUID] = []
    with db_transaction(
        session=session,
        isolation="READ COMMITTED",
        read_only=False,
        unavailable=AccountUnavailable,
    ):
        digest = lock_account(session, identity)
        user = session.scalar(
            select(User).where(User.auth_subject == identity.subject).with_for_update()
        )
        if user is None:
            raise LedgerNotFound
        if require_aal2_for_enrolled and user.mfa_required:
            require_aal2(identity)
        ledger_ids = session.scalars(
            select(LedgerMembership.ledger_id)
            .where(
                LedgerMembership.user_id == user.id,
            )
            .order_by(LedgerMembership.ledger_id)
        ).all()
        for ledger_id in ledger_ids:
            access = LedgerAccess(user_id=user.id, ledger_id=ledger_id, role="owner")
            _locked_ledger(session, access)
            members = _members(session, ledger_id)
            role = members.get(user.id)
            if role == "owner" and list(members.values()).count("owner") == 1:
                _erase_ledger(session, access)
                deleted.append(ledger_id)
        session.execute(
            delete(LedgerMembership).where(LedgerMembership.user_id == user.id)
        )
        for name, column in ACTOR_COLUMNS:
            table = Base.metadata.tables[name]
            session.execute(
                update(table).where(table.c[column] == user.id).values({column: None})
            )
        session.execute(delete(User).where(User.id == user.id))
        session.add(
            DeletionTombstone(
                subject_hash=digest,
                counts={
                    "users": 1,
                    "ledgers": len(deleted),
                    "memberships": len(ledger_ids),
                },
            )
        )
    return deleted


def set_mfa_required(
    *, session: Session, identity: ExternalIdentity, required: bool
) -> None:
    require_aal2(identity)
    with db_transaction(
        session=session,
        isolation="READ COMMITTED",
        read_only=False,
        unavailable=AccountUnavailable,
    ):
        lock_account(session, identity)
        user = session.scalar(
            select(User).where(User.auth_subject == identity.subject).with_for_update()
        )
        if user is None:
            raise LedgerNotFound
        if user.mfa_required == required:
            return
        user.mfa_required = required
        session.add(
            AuditEvent(
                user_id=user.id,
                event_type="account.mfa_policy_updated",
                resource_type="user",
                metadata_json={"required": required},
            )
        )

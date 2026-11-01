"""Serialize local account lifecycle with first-login provisioning."""

import hashlib
import json

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.auth.identity import ExternalIdentity
from app.models import DeletionTombstone


class AccountDeleted(Exception):
    pass


def subject_hash(identity: ExternalIdentity) -> str:
    return hashlib.sha256(
        json.dumps([identity.issuer, identity.subject], separators=(",", ":")).encode()
    ).hexdigest()


def lock_account(session: Session, identity: ExternalIdentity) -> str:
    digest = subject_hash(identity)
    session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:subject, 0))"),
        {"subject": digest},
    )
    return digest


def require_active_account(session: Session, identity: ExternalIdentity) -> None:
    digest = lock_account(session, identity)
    if session.scalar(
        select(DeletionTombstone.id).where(DeletionTombstone.subject_hash == digest)
    ):
        raise AccountDeleted

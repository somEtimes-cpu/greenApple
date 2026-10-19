from collections.abc import Iterator
from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, delete, update
from sqlalchemy.orm import Session
from test_categories_postgres import owner
from test_evidence_schema_postgres import bundle, file
from test_ledger_access_postgres import authorize

from app.models import EvidenceBundle, EvidenceFile, Ledger, LedgerMembership, User


@dataclass
class EvidenceSetup:
    engine: Engine
    user_id: UUID
    ledger_id: UUID
    other_user_id: UUID
    other_ledger_id: UUID
    bundle_id: UUID
    ordered_ids: list[UUID]


@pytest.fixture
def evidence_setup(postgres_engine: Engine) -> Iterator[EvidenceSetup]:
    with Session(postgres_engine) as session, session.begin():
        user_id, ledger_id = owner(session)
        other_user, other_ledger = owner(session)
        key = bundle(session, user_id=user_id, ledger_id=ledger_id)
        # Insert out of order; neither insertion order nor UUID sort is document order.
        rows = {
            order: file(session, ledger_id=ledger_id, bundle_id=key, order=order)
            for order in (9, 0, 4)
        }
        foreign = bundle(session, user_id=other_user, ledger_id=other_ledger)
        file(session, ledger_id=other_ledger, bundle_id=foreign, order=0)
        setup = EvidenceSetup(
            postgres_engine,
            user_id,
            ledger_id,
            other_user,
            other_ledger,
            key,
            [rows[0], rows[4], rows[9]],
        )
    try:
        yield setup
    finally:
        ledgers = (ledger_id, other_ledger)
        with postgres_engine.begin() as connection:
            for model in (EvidenceFile, EvidenceBundle, LedgerMembership):
                connection.execute(delete(model).where(model.ledger_id.in_(ledgers)))
            connection.execute(delete(Ledger).where(Ledger.id.in_(ledgers)))
            connection.execute(delete(User).where(User.id.in_((user_id, other_user))))


@pytest.mark.parametrize("role", ["owner", "editor", "viewer"])
def test_members_read_scoped_ordered_pages_and_deny_unrelated(
    evidence_setup: EvidenceSetup, role: str
) -> None:
    from app.evidence.service import (
        EvidenceNotFound,
        get_evidence_bundle_for_ledger,
        list_evidence_files_for_bundle,
    )

    setup = evidence_setup
    with setup.engine.begin() as connection:
        connection.execute(
            update(LedgerMembership)
            .where(LedgerMembership.ledger_id == setup.ledger_id)
            .values(role=role)
        )
    access = authorize(setup.engine, str(setup.user_id), setup.ledger_id)
    unrelated = authorize(setup.engine, str(setup.other_user_id), setup.other_ledger_id)
    with Session(setup.engine) as session, session.begin():
        parent = get_evidence_bundle_for_ledger(
            session=session, access=access, bundle_id=setup.bundle_id
        )
        assert parent.id == setup.bundle_id and parent.ledger_id == setup.ledger_id
        first = list_evidence_files_for_bundle(
            session=session, access=access, bundle_id=setup.bundle_id, limit=2
        )
        assert [row.id for row in first] == setup.ordered_ids[:2]
        assert [row.file_order for row in first] == [0, 4]
        second = list_evidence_files_for_bundle(
            session=session,
            access=access,
            bundle_id=setup.bundle_id,
            after_file_order=first[-1].file_order,
            limit=2,
        )
        assert [row.id for row in second] == setup.ordered_ids[2:]
        assert (
            list_evidence_files_for_bundle(
                session=session,
                access=access,
                bundle_id=setup.bundle_id,
                after_file_order=9,
            )
            == []
        )
        for context in (access, unrelated):
            keys = [uuid4()] if context is access else [setup.bundle_id, uuid4()]
            for key in keys:
                for read in (
                    get_evidence_bundle_for_ledger,
                    list_evidence_files_for_bundle,
                ):
                    with pytest.raises(EvidenceNotFound) as caught:
                        read(session=session, access=context, bundle_id=key)
                    assert not caught.value.args
        assert session.in_transaction()  # Reads never commit the caller's work.


@pytest.mark.parametrize(
    "after,limit", [(-2, 1), (-1, 0), (-1, 101), (True, 1), (-1, True)]
)
def test_invalid_page_bounds(
    evidence_setup: EvidenceSetup, after: int, limit: int
) -> None:
    from app.evidence.service import list_evidence_files_for_bundle

    setup = evidence_setup
    access = authorize(setup.engine, str(setup.user_id), setup.ledger_id)
    with Session(setup.engine) as session, session.begin(), pytest.raises(ValueError):
        list_evidence_files_for_bundle(
            session=session,
            access=access,
            bundle_id=setup.bundle_id,
            after_file_order=after,
            limit=limit,
        )


def test_membership_resolver_denies_foreign_and_revoked(
    evidence_setup: EvidenceSetup,
) -> None:
    from app.auth.ledger import LedgerNotFound

    setup = evidence_setup
    with pytest.raises(LedgerNotFound):
        authorize(setup.engine, str(setup.other_user_id), setup.ledger_id)
    with setup.engine.begin() as connection:
        connection.execute(
            delete(LedgerMembership).where(
                LedgerMembership.ledger_id == setup.ledger_id,
                LedgerMembership.user_id == setup.user_id,
            )
        )
    with pytest.raises(LedgerNotFound):
        authorize(setup.engine, str(setup.user_id), setup.ledger_id)

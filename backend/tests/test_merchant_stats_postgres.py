"""Offline source, lifecycle, isolation and concurrent write proofs for PEI-062."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from decimal import Decimal, localcontext
from threading import Barrier
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, event, func, insert, select, update
from sqlalchemy.orm import Session
from test_evidence_jobs_postgres import job_runtime
from test_evidence_upload_http_postgres import UploadSetup, upload_setup
from test_extraction_jobs_postgres import ExtractionSetup, extraction_setup
from test_proposal_actions_postgres import action_case, post

from app.auth.identity import ExternalIdentity
from app.auth.ledger import LedgerAccess, require_ledger_access
from app.merchants.service import get_or_create_merchant_for_ledger
from app.merchants.stats import (
    MerchantCategoryProfile,
    MerchantNotFound,
    merchant_category_profile,
)
from app.models import (
    AllocationSource,
    Category,
    Ledger,
    LedgerMembership,
    Merchant,
    Transaction,
)
from app.transactions.allocations import replace_allocations_in_transaction
from app.transactions.allocations_contracts import AllocationInput
from app.transactions.contracts import TransactionCreate, TransactionPatch
from app.transactions.service import (
    create_transaction,
    transaction_resource,
    update_transaction,
    void_transaction,
)

__all__ = ["upload_setup", "job_runtime", "extraction_setup", "action_case"]
AS_OF = date(2026, 11, 1)


def category(
    setup: UploadSetup,
    *,
    access: LedgerAccess | None = None,
    unclassified: bool = False,
) -> UUID:
    with setup.engine.begin() as conn:
        return conn.execute(
            insert(Category)
            .values(
                id=uuid4(),
                ledger_id=(access or setup.access).ledger_id,
                name="Unclassified" if unclassified else str(uuid4()),
                direction_scope="both",
                is_system=unclassified,
            )
            .returning(Category.id)
        ).scalar_one()


def create(
    setup: UploadSetup,
    category_id: UUID,
    *,
    access: LedgerAccess | None = None,
    **changes: Any,
) -> UUID:
    with Session(setup.engine) as session:
        return create_transaction(
            session=session,
            access=access or setup.access,
            data=TransactionCreate.model_validate(
                dict(
                    direction="outflow",
                    transaction_kind="purchase",
                    amount="1.0001",
                    currency="USD",
                    occurred_on=AS_OF,
                    merchant_display_name="Same merchant",
                    allocations=[dict(category_id=category_id, amount="1.0001")],
                )
                | changes
            ),
        ).id


def merchant(setup: UploadSetup, key: UUID) -> UUID:
    with setup.engine.connect() as conn:
        result = conn.execute(
            select(Transaction.merchant_id).where(Transaction.id == key)
        ).scalar_one()
        assert result is not None
        return result


def profile(
    setup: UploadSetup,
    key: UUID,
    as_of: date = AS_OF,
    access: LedgerAccess | None = None,
) -> list[MerchantCategoryProfile]:
    with setup.engine.connect() as conn:
        return merchant_category_profile(
            access or setup.access, key, as_of, connection=conn
        )


@pytest.mark.parametrize(
    ("occurred", "as_of", "weight"),
    [
        (date(2026, 11, 2), AS_OF, "1"),
        (date(2026, 8, 1), AS_OF, "1"),
        (date(2026, 7, 31), AS_OF, ".5"),
        (date(2025, 11, 1), AS_OF, ".5"),
        (date(2025, 10, 31), AS_OF, ".25"),
        (date(2026, 2, 28), date(2026, 5, 31), "1"),
        (date(2026, 2, 27), date(2026, 5, 31), ".5"),
        (date(2023, 2, 28), date(2024, 2, 29), ".5"),
    ],
)
def test_calendar_bucket_boundaries(
    upload_setup: UploadSetup, occurred: date, as_of: date, weight: str
) -> None:
    setup = upload_setup
    key = create(setup, category(setup), occurred_on=occurred)
    row = profile(setup, merchant(setup, key), as_of)[0]
    assert row.weighted_score == Decimal(weight)
    assert row.transaction_count == 1 and row.share == Decimal("1.00000000")


def test_timezone_midnight_and_aging_without_writes(upload_setup: UploadSetup) -> None:
    setup = upload_setup
    with setup.engine.begin() as conn:
        conn.execute(
            update(Ledger)
            .where(Ledger.id == setup.access.ledger_id)
            .values(timezone="America/Chicago")
        )
    key = merchant(setup, create(setup, category(setup), occurred_on=date(2026, 8, 1)))
    assert (
        profile(setup, key, datetime(2026, 11, 2, 5, 59, tzinfo=UTC))[0].weighted_score
        == 1
    )
    assert profile(setup, key, datetime(2026, 11, 2, 6, tzinfo=UTC))[
        0
    ].weighted_score == Decimal(".5")
    assert profile(setup, key, date(2027, 8, 2))[0].weighted_score == Decimal(".25")
    with pytest.raises(ValueError, match="timezone-aware"):
        profile(setup, key, datetime(2026, 11, 2))


def test_recent_signal_beats_older_majority(upload_setup: UploadSetup) -> None:
    setup = upload_setup
    recent, older = category(setup), category(setup)
    key = merchant(setup, create(setup, recent))
    for _ in range(3):
        create(setup, older, occurred_on=date(2024, 1, 1))
    rows = profile(setup, key)
    assert [r.category_id for r in rows] == [recent, older]
    assert [r.transaction_count for r in rows] == [1, 3]
    assert [r.weighted_score for r in rows] == [Decimal(1), Decimal(".75")]
    assert [r.share for r in rows] == [Decimal(".57142857"), Decimal(".42857143")]


@pytest.mark.parametrize("fallback_name", ["Unclassified", "uNcLaSsIfIeD"])
def test_exclusions_and_empty_profile(
    upload_setup: UploadSetup, fallback_name: str
) -> None:
    setup = upload_setup
    chosen, unknown = category(setup), category(setup, unclassified=True)
    with setup.engine.begin() as conn:
        conn.execute(
            update(Category).where(Category.id == unknown).values(name=fallback_name)
        )
    key = merchant(setup, create(setup, unknown))
    create(setup, chosen, transaction_kind="transfer")
    voided = create(setup, chosen)
    with Session(setup.engine) as session:
        void_transaction(session=session, access=setup.access, transaction_id=voided)
    create(setup, chosen, merchant_display_name=None)
    create(setup, chosen, amount="0", allocations=[])
    assert profile(setup, key) == []


def test_split_allocations_precision_and_stable_ties(upload_setup: UploadSetup) -> None:
    setup = upload_setup
    one, two = category(setup), category(setup)
    key = merchant(
        setup,
        create(
            setup,
            one,
            amount="999999999999998.9999",
            allocations=[
                dict(category_id=one, amount="999999999999998.6666"),
                dict(category_id=two, amount="0.3333"),
            ],
        ),
    )
    with localcontext() as context:
        context.prec = 4
        rows = profile(setup, key)
    assert [r.category_id for r in rows] == sorted([one, two])
    by_category = {r.category_id: r for r in rows}
    assert by_category[one].allocated_amount == Decimal("999999999999998.6666")
    assert by_category[two].allocated_amount == Decimal(".3333")
    assert all(
        r.transaction_count == 1 and r.share == Decimal(".50000000") for r in rows
    )


def test_rename_allocation_date_kind_edits_and_void_restore(
    upload_setup: UploadSetup,
) -> None:
    setup = upload_setup
    one, two = category(setup), category(setup)
    tx = create(setup, one)
    old = merchant(setup, tx)
    with Session(setup.engine) as session:
        update_transaction(
            session=session,
            access=setup.access,
            transaction_id=tx,
            data=TransactionPatch.model_validate(
                dict(
                    merchant_display_name="Renamed",
                    occurred_on="2024-01-01",
                    allocations=[dict(category_id=two, amount="1.0001")],
                )
            ),
        )
    new = merchant(setup, tx)
    assert new != old and profile(setup, old) == []
    row = profile(setup, new)[0]
    assert row.category_id == two and row.weighted_score == Decimal(".25")
    with Session(setup.engine) as session:
        update_transaction(
            session=session,
            access=setup.access,
            transaction_id=tx,
            data=TransactionPatch.model_validate(dict(transaction_kind="transfer")),
        )
    assert profile(setup, new) == []
    with Session(setup.engine) as session:
        update_transaction(
            session=session,
            access=setup.access,
            transaction_id=tx,
            data=TransactionPatch.model_validate(dict(transaction_kind="purchase")),
        )
        void_transaction(session=session, access=setup.access, transaction_id=tx)
    assert profile(setup, new) == []
    # No unvoid API exists; restore source status directly to prove read semantics.
    with setup.engine.begin() as conn:
        conn.execute(
            update(Transaction)
            .where(
                Transaction.ledger_id == setup.access.ledger_id, Transaction.id == tx
            )
            .values(status="confirmed")
        )
    assert profile(setup, new) == [row]
    with Session(setup.engine) as session:
        update_transaction(
            session=session,
            access=setup.access,
            transaction_id=tx,
            data=TransactionPatch.model_validate(dict(merchant_display_name=None)),
        )
    assert profile(setup, new) == []


def test_read_observes_standalone_allocation_replacement(
    upload_setup: UploadSetup,
) -> None:
    setup = upload_setup
    one, two = category(setup), category(setup)
    tx = create(setup, one)
    with (
        Session(setup.engine) as session,
        transaction_resource(session=session, mode="write") as conn,
    ):
        replace_allocations_in_transaction(
            connection=conn,
            access=setup.access,
            transaction_id=tx,
            allocations=(
                AllocationInput(
                    category_id=two,
                    amount=Decimal("1.0001"),
                    source=AllocationSource.USER,
                    confidence=None,
                    user_confirmed=True,
                ),
            ),
        )
    assert [row.category_id for row in profile(setup, merchant(setup, tx))] == [two]


def test_read_observes_date_only_edit(
    upload_setup: UploadSetup,
) -> None:
    setup = upload_setup
    tx = create(setup, category(setup))
    key = merchant(setup, tx)
    with Session(setup.engine) as session:
        update_transaction(
            session=session,
            access=setup.access,
            transaction_id=tx,
            data=TransactionPatch.model_validate({"occurred_on": "2024-01-01"}),
        )
    assert profile(setup, key)[0].weighted_score == Decimal(".25")


def test_same_names_in_two_ledgers_are_independent_and_foreign_read_denied(
    upload_setup: UploadSetup,
) -> None:
    setup = upload_setup
    own = merchant(setup, create(setup, category(setup)))
    foreign = merchant(
        setup, create(setup, category(setup, access=setup.other), access=setup.other)
    )
    assert own != foreign
    assert profile(setup, own)[0].transaction_count == 1
    assert profile(setup, foreign, access=setup.other)[0].transaction_count == 1
    for missing in [foreign, uuid4()]:
        with pytest.raises(MerchantNotFound):
            profile(setup, missing)
    with setup.engine.begin() as conn:
        conn.execute(
            insert(LedgerMembership).values(
                ledger_id=setup.access.ledger_id,
                user_id=setup.other.user_id,
                role="viewer",
            )
        )
    with Session(setup.engine) as session:
        member = require_ledger_access(
            identity=ExternalIdentity(
                issuer="https://example.invalid",
                subject=str(setup.other.user_id),
                expires_at=datetime(2030, 1, 1, tzinfo=UTC),
            ),
            ledger_id=setup.access.ledger_id,
            minimum_role="viewer",
            session=session,
            trusted_issuer="https://example.invalid",
        )
    assert profile(setup, own, access=member) == profile(setup, own)


def test_read_counts_accepted_proposal_once_after_replay(
    action_case: tuple[ExtractionSetup, UUID, dict[str, Any]],
) -> None:
    case, proposal_id, body = action_case
    chosen = category(case.upload)
    body["allocations"] = [dict(category_id=str(chosen), amount=body["amount"])]
    response = post(case, proposal_id, json=body)
    assert response.status_code == 201
    key = merchant(case.upload, UUID(response.json()["id"]))
    before = profile(case.upload, key)
    assert len(before) == 1 and before[0].transaction_count == 1
    assert before[0].allocated_amount == Decimal(body["amount"])
    assert post(case, proposal_id, json=body).status_code == 200
    assert profile(case.upload, key) == before


def test_large_aggregate_does_not_reject_valid_transaction(
    upload_setup: UploadSetup,
) -> None:
    setup = upload_setup
    chosen = category(setup)
    key = merchant(
        setup,
        create(
            setup,
            chosen,
            amount="999999999999999.9999",
            allocations=[dict(category_id=chosen, amount="999999999999999.9999")],
        ),
    )
    create(setup, chosen)
    row = profile(setup, key)[0]
    assert row.allocated_amount == Decimal("1000000000000001.0000")
    assert row.transaction_count == 2


def test_two_concurrent_writes_do_not_lose_a_transaction(
    upload_setup: UploadSetup,
) -> None:
    setup = upload_setup
    chosen = category(setup)
    with setup.engine.begin() as conn:
        key, _ = get_or_create_merchant_for_ledger(
            connection=conn,
            ledger_id=setup.access.ledger_id,
            display_name="Same merchant",
        )
    assert key is not None
    barrier = Barrier(2)

    def synchronize(
        conn: Connection,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if statement.startswith("INSERT INTO transactions "):
            barrier.wait(timeout=10)

    event.listen(setup.engine, "after_cursor_execute", synchronize)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            one = pool.submit(create, setup, chosen)
            two = pool.submit(create, setup, chosen)
            assert one.result(timeout=20) != two.result(timeout=20)
    finally:
        event.remove(setup.engine, "after_cursor_execute", synchronize)
    row = profile(setup, key)[0]
    assert row.transaction_count == 2 and row.allocated_amount == Decimal("2.0002")
    assert profile(setup, key)[0].transaction_count == 2
    with setup.engine.connect() as conn:
        assert (
            conn.scalar(
                select(func.count())
                .select_from(Merchant)
                .where(Merchant.ledger_id == setup.access.ledger_id)
            )
            == 1
        )

"""Real JWT/membership and database attachment boundaries; synthetic evidence."""

from collections.abc import Iterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, event, select, update
from sqlalchemy.orm import Session
from test_evidence_upload_http_postgres import PNG, UploadSetup, code, upload_setup

from app.models import AuditEvent, LedgerMembership, Transaction
from app.transactions.contracts import TransactionEvidenceLink

__all__ = ["upload_setup"]


def request(
    setup: UploadSetup, method: str, transaction: str, suffix: str = "", **kwargs: Any
) -> Any:
    actor = kwargs.pop("actor", setup.access)
    ledger = kwargs.pop("ledger", actor.ledger_id)
    return setup.client.request(
        method,
        f"/api/v1/ledgers/{ledger}/transactions/{transaction}/evidence{suffix}",
        headers={
            "Authorization": "Bearer " + setup.token_for(subject=str(actor.user_id))
        },
        **kwargs,
    )


def transaction(setup: UploadSetup, *, other: bool = False) -> dict[str, Any]:
    actor = setup.other if other else setup.access
    response = setup.client.post(
        f"/api/v1/ledgers/{actor.ledger_id}/transactions",
        headers={
            "Authorization": "Bearer " + setup.token_for(subject=str(actor.user_id))
        },
        json={
            "direction": "outflow",
            "transaction_kind": "purchase",
            "amount": "0.0000",
            "currency": "USD",
            "occurred_on": "2026-10-18",
            "allocations": [],
        },
    )
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


@pytest.fixture
def links(upload_setup: UploadSetup) -> Iterator[UploadSetup]:
    yield upload_setup
    from app.models import TransactionEvidence

    with upload_setup.engine.begin() as conn:
        ledgers = (upload_setup.access.ledger_id, upload_setup.other.ledger_id)
        conn.execute(
            delete(TransactionEvidence).where(
                TransactionEvidence.ledger_id.in_(ledgers)
            )
        )
        conn.execute(delete(Transaction).where(Transaction.ledger_id.in_(ledgers)))


@pytest.mark.parametrize("role", ["owner", "editor"])
def test_attach_idempotent_many_to_many_order_and_detach(
    links: UploadSetup, role: str
) -> None:
    setup = links
    a, b = transaction(setup), transaction(setup)
    bundles = [setup.post([PNG + bytes([i])]).json()["id"] for i in range(2)]
    with setup.engine.begin() as conn:
        conn.execute(
            update(LedgerMembership)
            .where(LedgerMembership.ledger_id == setup.access.ledger_id)
            .values(role=role)
        )
    first = request(setup, "PUT", a["id"], "/" + bundles[1])
    assert first.status_code == 200, first.text
    assert first.json()["relation_type"] == "supports"
    assert request(setup, "PUT", a["id"], "/" + bundles[1]).json() == first.json()
    assert request(setup, "PUT", a["id"], "/" + bundles[0]).status_code == 200
    assert request(setup, "PUT", b["id"], "/" + bundles[1]).status_code == 200
    page = request(setup, "GET", a["id"], "?limit=1").json()
    assert [row["id"] for row in page["items"]] == [bundles[1]]
    assert page["items"][0]["file_count"] == 1
    assert page["items"][0]["first_file"]["state"] == "not_processed"
    assert (
        request(setup, "GET", a["id"], "?cursor=" + page["next_cursor"]).json()[
            "items"
        ][0]["id"]
        == bundles[0]
    )
    assert (
        request(setup, "GET", a["id"], "?bundle_ids=" + bundles[0]).json()["items"][0][
            "id"
        ]
        == bundles[0]
    )
    with Session(setup.engine) as session:
        row = session.get(Transaction, UUID(a["id"]))
        assert (
            row is not None
            and row.updated_at.isoformat().replace("+00:00", "Z") == a["updated_at"]
        )
        audits = list(
            session.scalars(
                select(AuditEvent).where(
                    AuditEvent.event_type == "transaction.evidence_attached"
                )
            )
        )
        assert len(audits) == 3 and all(
            event.ledger_id == setup.access.ledger_id for event in audits
        )
    assert request(setup, "DELETE", a["id"], "/" + bundles[1]).status_code == 200
    code(request(setup, "DELETE", a["id"], "/" + bundles[1]), 404, "not_found")
    assert request(setup, "GET", b["id"]).json()["items"][0]["id"] == bundles[1]


def test_private_404_mixed_ledgers_viewer_and_void(links: UploadSetup) -> None:
    setup = links
    own, foreign = transaction(setup), transaction(setup, other=True)
    bundle = setup.post([PNG]).json()["id"]
    foreign_bundle = setup.post(
        [PNG],
        ledger=setup.other.ledger_id,
        headers={
            "Authorization": "Bearer "
            + setup.token_for(subject=str(setup.other.user_id))
        },
    ).json()["id"]
    for method in ("PUT", "DELETE"):
        for tx, evidence in (
            (own["id"], foreign_bundle),
            (foreign["id"], bundle),
            (str(uuid4()), bundle),
            (own["id"], str(uuid4())),
        ):
            denied = request(setup, method, tx, "/" + evidence)
            code(denied, 404, "not_found")
        code(
            request(setup, method, own["id"], "/" + bundle, actor=setup.other),
            404,
            "not_found",
        )
    code(request(setup, "GET", own["id"], actor=setup.other), 404, "not_found")
    code(request(setup, "GET", foreign["id"]), 404, "not_found")
    assert request(setup, "PUT", own["id"], "/" + bundle).status_code == 200
    with setup.engine.begin() as conn:
        conn.execute(
            update(LedgerMembership)
            .where(LedgerMembership.ledger_id == setup.access.ledger_id)
            .values(role="viewer")
        )
    assert request(setup, "GET", own["id"]).json()["items"][0]["id"] == bundle
    for method in ("PUT", "DELETE"):
        code(
            request(setup, method, own["id"], "/" + bundle),
            403,
            "insufficient_ledger_role",
        )
    with setup.engine.begin() as conn:
        conn.execute(
            update(LedgerMembership)
            .where(LedgerMembership.ledger_id == setup.access.ledger_id)
            .values(role="owner")
        )
        conn.execute(
            update(Transaction)
            .where(Transaction.id == UUID(own["id"]))
            .values(status="voided")
        )
    for method in ("PUT", "DELETE"):
        code(request(setup, method, own["id"], "/" + bundle), 409, "transaction_voided")
        code(request(setup, method, own["id"], "/" + foreign_bundle), 404, "not_found")
    assert request(setup, "GET", own["id"]).status_code == 200


def test_audit_failure_rolls_back_and_sanitizes(links: UploadSetup) -> None:
    setup = links
    tx = transaction(setup)["id"]
    bundle = setup.post([PNG]).json()["id"]

    def fail(*args: Any) -> None:
        if args[2].startswith("INSERT INTO audit_events"):
            raise RuntimeError("private-evidence-sentinel")

    engine = setup.app.state.provisioning_engine
    for method in ("PUT", "DELETE"):
        if method == "DELETE":
            assert request(setup, "PUT", tx, "/" + bundle).status_code == 200
        event.listen(engine, "before_cursor_execute", fail)
        try:
            response = request(setup, method, tx, "/" + bundle)
        finally:
            event.remove(engine, "before_cursor_execute", fail)
        assert (
            response.status_code == 500
            and "private-evidence-sentinel" not in response.text
        )
        assert len(request(setup, "GET", tx).json()["items"]) == (method == "DELETE")


@pytest.mark.parametrize("role", ["viewer", None])
def test_service_rechecks_stale_write_membership(
    links: UploadSetup, role: str | None
) -> None:
    from app.auth.ledger import InsufficientLedgerRole, LedgerNotFound
    from app.transactions.service import change_transaction_evidence

    setup = links
    tx = transaction(setup)["id"]
    bundle = setup.post([PNG]).json()["id"]
    with setup.engine.begin() as conn:
        where = LedgerMembership.ledger_id == setup.access.ledger_id
        conn.execute(
            delete(LedgerMembership).where(where)
            if role is None
            else update(LedgerMembership).where(where).values(role=role)
        )
    with (
        Session(setup.engine) as session,
        pytest.raises(LedgerNotFound if role is None else InsufficientLedgerRole),
    ):
        change_transaction_evidence(
            access=setup.access,
            session=session,
            transaction_id=UUID(tx),
            bundle_id=UUID(bundle),
            attach=True,
        )


def test_concurrent_attach_is_idempotent_and_void_serializes(
    links: UploadSetup,
) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier, Event

    from app.transactions.contracts import TransactionVoided
    from app.transactions.service import change_transaction_evidence

    setup = links
    tx = UUID(transaction(setup)["id"])
    bundle = UUID(setup.post([PNG]).json()["id"])
    barrier = Barrier(2)

    def attach() -> TransactionEvidenceLink:
        barrier.wait(timeout=5)
        with Session(setup.engine) as session:
            return change_transaction_evidence(
                access=setup.access,
                session=session,
                transaction_id=tx,
                bundle_id=bundle,
                attach=True,
            )

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.submit(attach), pool.submit(attach)
        assert first.result(timeout=10) == second.result(timeout=10)
    with Session(setup.engine) as session:
        assert (
            len(
                list(
                    session.scalars(
                        select(AuditEvent).where(
                            AuditEvent.event_type == "transaction.evidence_attached",
                            AuditEvent.resource_id == tx,
                        )
                    )
                )
            )
            == 1
        )
    attempted = Event()

    def observe(*args: Any) -> None:
        if "FROM transactions" in args[2] and "FOR UPDATE" in args[2]:
            attempted.set()

    def detach() -> TransactionEvidenceLink:
        with Session(setup.engine) as session:
            return change_transaction_evidence(
                access=setup.access,
                session=session,
                transaction_id=tx,
                bundle_id=bundle,
                attach=False,
            )

    with ThreadPoolExecutor(max_workers=1) as pool:
        with setup.engine.begin() as conn:
            conn.execute(
                select(Transaction).where(Transaction.id == tx).with_for_update()
            )
            event.listen(setup.engine, "before_cursor_execute", observe)
            pending = pool.submit(detach)
            try:
                assert attempted.wait(timeout=5)
                conn.execute(
                    update(Transaction)
                    .where(Transaction.id == tx)
                    .values(status="voided")
                )
            finally:
                event.remove(setup.engine, "before_cursor_execute", observe)
        with pytest.raises(TransactionVoided):
            pending.result(timeout=10)
    assert request(setup, "GET", str(tx)).json()["items"][0]["id"] == str(bundle)


@pytest.mark.parametrize(
    "suffix",
    [
        "?limit=0",
        "?limit=51",
        "?limit=1&limit=2",
        "?cursor=bad",
        "?bundle_ids=",
        "?private=value",
    ],
)
def test_read_rejects_malformed_queries_privately(
    links: UploadSetup, suffix: str
) -> None:
    tx = transaction(links)["id"]
    code(request(links, "GET", tx, suffix), 422, "validation_error")


def test_own_ledger_denies_unrelated_actor_and_foreign_cursor_without_side_effects(
    links: UploadSetup,
) -> None:
    from app.models import TransactionEvidence

    setup = links
    tx = transaction(setup)["id"]
    other_tx = transaction(setup, other=True)["id"]
    bundle = setup.post([PNG]).json()["id"]
    other_bundle = setup.post(
        [PNG],
        ledger=setup.other.ledger_id,
        headers={
            "Authorization": "Bearer "
            + setup.token_for(subject=str(setup.other.user_id))
        },
    ).json()["id"]
    assert (
        request(
            setup, "PUT", other_tx, "/" + other_bundle, actor=setup.other
        ).status_code
        == 200
    )
    assert (
        request(setup, "GET", other_tx, actor=setup.other).json()["items"][0]["id"]
        == other_bundle
    )
    for method, suffix in (
        ("GET", ""),
        ("PUT", "/" + bundle),
        ("DELETE", "/" + bundle),
    ):
        existing = request(
            setup, method, tx, suffix, actor=setup.other, ledger=setup.access.ledger_id
        )
        missing = request(
            setup,
            method,
            str(uuid4()),
            suffix,
            actor=setup.other,
            ledger=setup.access.ledger_id,
        )
        code(existing, 404, "not_found")
        assert existing.json() == missing.json()
    code(request(setup, "GET", tx, "?cursor=" + other_bundle), 404, "not_found")
    # Candidate filtering reveals only links in the current ledger/transaction.
    assert (
        request(setup, "GET", tx, "?bundle_ids=" + other_bundle).json()["items"] == []
    )
    for method in ("PUT", "DELETE"):
        code(
            request(setup, method, tx, "/" + bundle, content=b"private-sentinel"),
            422,
            "validation_error",
        )
    with Session(setup.engine) as session:
        assert (
            list(
                session.scalars(
                    select(TransactionEvidence).where(
                        TransactionEvidence.ledger_id == setup.access.ledger_id
                    )
                )
            )
            == []
        )


def test_scoped_sql_preserves_both_parent_records(links: UploadSetup) -> None:
    from app.models import EvidenceBundle

    setup = links
    tx = UUID(transaction(setup)["id"])
    bundle = UUID(setup.post([PNG]).json()["id"])
    with setup.engine.begin() as conn:
        conn.execute(
            update(EvidenceBundle)
            .where(EvidenceBundle.id == bundle)
            .values(status="ready")
        )

    def parents() -> tuple[Any, Any]:
        with setup.engine.connect() as conn:
            return (
                conn.execute(select(Transaction).where(Transaction.id == tx)).one(),
                conn.execute(
                    select(EvidenceBundle).where(EvidenceBundle.id == bundle)
                ).one(),
            )

    before = parents()
    statements: list[str] = []

    def observe(*args: Any) -> None:
        statements.append(args[2])

    engine = setup.app.state.provisioning_engine
    event.listen(engine, "before_cursor_execute", observe)
    try:
        assert request(setup, "PUT", str(tx), "/" + str(bundle)).status_code == 200
        assert request(setup, "GET", str(tx)).status_code == 200
        assert request(setup, "DELETE", str(tx), "/" + str(bundle)).status_code == 200
    finally:
        event.remove(engine, "before_cursor_execute", observe)
    assert parents() == before
    assert any("FROM transactions" in sql and "FOR UPDATE" in sql for sql in statements)
    for sql in statements:
        if sql.startswith(("SELECT", "DELETE")) and any(
            table in sql
            for table in (
                "transaction_evidence",
                "evidence_bundles",
                "evidence_files",
                "FROM transactions",
            )
        ):
            assert "WHERE" in sql and "ledger_id" in sql.split("WHERE", 1)[1]

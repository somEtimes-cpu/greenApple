"""Offline real JWT, membership, money and audit boundaries for relations."""

from collections.abc import Iterator
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import delete
from test_evidence_upload_http_postgres import UploadSetup, code, upload_setup

from app.models import TransactionRelation

__all__ = ["upload_setup"]


@pytest.fixture
def relations(upload_setup: UploadSetup) -> Iterator[UploadSetup]:
    try:
        yield upload_setup
    finally:
        with upload_setup.engine.begin() as conn:
            conn.execute(
                delete(TransactionRelation).where(
                    TransactionRelation.ledger_id.in_(
                        (upload_setup.access.ledger_id, upload_setup.other.ledger_id)
                    )
                )
            )


def tx(
    setup: UploadSetup, amount: str = "15", direction: str = "outflow", **changes: Any
) -> str:
    from sqlalchemy import insert

    from app.models import Category

    actor = changes.pop("actor", setup.access)
    with setup.engine.begin() as conn:
        category = conn.execute(
            insert(Category)
            .values(
                ledger_id=actor.ledger_id,
                name="Synthetic " + uuid4().hex,
                direction_scope="both",
            )
            .returning(Category.id)
        ).scalar_one()
    response = setup.client.post(
        f"/api/v1/ledgers/{actor.ledger_id}/transactions",
        headers={
            "Authorization": "Bearer " + setup.token_for(subject=str(actor.user_id))
        },
        json=dict(
            direction=direction,
            transaction_kind="adjustment",
            amount=amount,
            currency="USD",
            occurred_on="2026-11-01",
            merchant_display_name="Synthetic",
            allocations=[dict(category_id=str(category), amount=amount)]
            if amount != "0"
            else [],
        )
        | changes,
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def request(
    setup: UploadSetup, method: str, transaction: str, suffix: str = "", **kwargs: Any
) -> Any:
    actor = kwargs.pop("actor", setup.access)
    ledger = kwargs.pop("ledger", setup.access.ledger_id)
    return setup.client.request(
        method,
        f"/api/v1/ledgers/{ledger}/transactions/{transaction}/relations{suffix}",
        headers={
            "Authorization": "Bearer " + setup.token_for(subject=str(actor.user_id))
        },
        **kwargs,
    )


def link(
    setup: UploadSetup,
    source: str,
    target: str,
    amount: str | None = "10",
    kind: str = "refund_of",
    **kwargs: Any,
) -> Any:
    return request(
        setup,
        "POST",
        source,
        json=dict(to_transaction_id=target, relation_type=kind, amount=amount),
        **kwargs,
    )


def test_partial_refunds_idempotency_conflict_and_totals(
    relations: UploadSetup,
) -> None:
    setup = relations
    original, a, b, c = (
        tx(setup),
        tx(setup, "10", "inflow"),
        tx(setup, "5", "inflow"),
        tx(setup, "0.01", "inflow"),
    )
    first = link(setup, a, original)
    assert first.status_code == 201, first.text
    assert (
        first.json()["amount"] == "10.0000" and first.json()["user_confirmed"] is True
    )
    repeated = link(setup, a, original, "10.0000")
    assert repeated.status_code == 200 and repeated.json() == first.json()
    code(link(setup, a, original, "9"), 409, "relation_conflict")
    assert link(setup, b, original, "5").status_code == 201
    code(link(setup, c, original, "0.01"), 422, "refund_limit_exceeded")
    page = request(setup, "GET", original).json()
    assert (
        page["refunded_total"] == "15.0000" and page["refundable_remaining"] == "0.0000"
    )
    assert {row["counterpart"]["id"] for row in page["items"]} == {a, b}
    assert request(setup, "GET", a).json()["items"][0]["counterpart"]["id"] == original
    assert (
        request(setup, "DELETE", original, "/" + first.json()["id"]).status_code == 204
    )
    assert request(setup, "GET", original).json()["refunded_total"] == "5.0000"


@pytest.mark.parametrize(
    "kind,source_direction,target_direction,source_amount,target_amount,amount,valid",
    [
        ("refund_of", "inflow", "outflow", "10", "15", "10", True),
        ("refund_of", "outflow", "outflow", "10", "15", "10", False),
        ("refund_of", "inflow", "inflow", "10", "15", "10", False),
        ("refund_of", "inflow", "outflow", "10", "15", None, False),
        ("refund_of", "inflow", "outflow", "10", "15", "10.0001", False),
        ("reversal_of", "inflow", "outflow", "15", "15", "15", True),
        ("reversal_of", "outflow", "inflow", "15", "15", "15", True),
        ("reversal_of", "inflow", "inflow", "15", "15", "15", False),
        ("reversal_of", "inflow", "outflow", "15", "15", "14", False),
        ("reversal_of", "inflow", "outflow", "14", "15", "14", False),
        ("reversal_of", "inflow", "outflow", "15", "15", None, False),
        ("duplicate_of", "outflow", "outflow", "10", "15", None, True),
        ("duplicate_of", "inflow", "inflow", "10", "15", None, True),
        ("duplicate_of", "inflow", "outflow", "10", "15", None, False),
        ("duplicate_of", "outflow", "outflow", "10", "15", "1", False),
        ("related_to", "inflow", "outflow", "10", "15", None, True),
        ("related_to", "outflow", "outflow", "10", "15", "100", True),
    ],
)
def test_relation_rules(
    relations: UploadSetup,
    kind: str,
    source_direction: str,
    target_direction: str,
    source_amount: str,
    target_amount: str,
    amount: str | None,
    valid: bool,
) -> None:
    source = tx(relations, source_amount, source_direction)
    target = tx(relations, target_amount, target_direction)
    response = link(relations, source, target, amount, kind)
    if valid:
        assert response.status_code == 201, response.text
    else:
        code(response, 422, "invalid_relation")


@pytest.mark.parametrize(
    "kind", ["refund_of", "reversal_of", "duplicate_of", "related_to"]
)
def test_self_links_and_currency_rules(relations: UploadSetup, kind: str) -> None:
    setup = relations
    source = tx(setup, "15", "inflow")
    target = tx(
        setup, "15", "outflow" if kind != "duplicate_of" else "inflow", currency="EUR"
    )
    amount = None if kind == "duplicate_of" else "15"
    code(link(setup, source, source, amount, kind), 422, "invalid_relation")
    response = link(setup, source, target, amount, kind)
    if kind in {"refund_of", "reversal_of"}:
        code(response, 422, "invalid_relation")
    else:
        assert response.status_code == 201


@pytest.mark.parametrize("amount", ["0", "0.0000", "-1", "0.00001", "NaN", 0.1])
def test_invalid_amount_http(relations: UploadSetup, amount: Any) -> None:
    source, target = tx(relations, "1", "inflow"), tx(relations)
    code(link(relations, source, target, amount), 422, "validation_error")


def transaction_request(
    setup: UploadSetup, method: str, key: str = "", **kwargs: Any
) -> Any:
    return setup.client.request(
        method,
        f"/api/v1/ledgers/{setup.access.ledger_id}/transactions"
        + ("/" + key if key else ""),
        headers={
            "Authorization": "Bearer "
            + setup.token_for(subject=str(setup.access.user_id))
        },
        **kwargs,
    )


def test_precision_void_retention_pagination_and_unchanged_transactions(
    relations: UploadSetup,
) -> None:
    from sqlalchemy import select

    from app.models import CorrectionEvent, Transaction, TransactionAllocation

    setup = relations
    original = tx(setup, "0.0002")
    refunds = [tx(setup, "0.0001", "inflow") for _ in range(2)]
    detail = transaction_request(setup, "GET", original).json()
    listing = transaction_request(setup, "GET").json()
    with setup.engine.connect() as conn:
        before = [
            conn.execute(select(model)).all()
            for model in (Transaction, TransactionAllocation, CorrectionEvent)
        ]
    for refund in refunds:
        assert link(setup, refund, original, "0.0001").status_code == 201
    assert transaction_request(setup, "GET", original).json() == detail
    assert transaction_request(setup, "GET").json() == listing
    with setup.engine.connect() as conn:
        assert [
            conn.execute(select(model)).all()
            for model in (Transaction, TransactionAllocation, CorrectionEvent)
        ] == before
    page = request(setup, "GET", original, "?limit=1").json()
    assert len(page["items"]) == 1 and page["refunded_total"] == "0.0002"
    rest = request(
        setup, "GET", original, "?limit=1&cursor=" + page["next_cursor"]
    ).json()
    assert len(rest["items"]) == 1 and rest["next_cursor"] is None
    assert rest["items"][0]["id"] != page["items"][0]["id"]
    assert transaction_request(setup, "POST", refunds[0] + "/void").status_code == 200
    active = request(setup, "GET", original).json()
    assert len(active["items"]) == 1 and active["refunded_total"] == "0.0001"
    assert active["refundable_remaining"] == "0.0001"
    history = request(setup, "GET", original, "?active=false").json()
    assert (
        len(history["items"]) == 2
        and sum(row["active"] for row in history["items"]) == 1
    )
    code(link(setup, refunds[0], original, "0.0001"), 409, "transaction_voided")
    replacement = tx(setup, "0.0001", "inflow")
    assert link(setup, replacement, original, "0.0001").status_code == 201
    assert transaction_request(setup, "POST", original + "/void").status_code == 200
    assert request(setup, "GET", replacement).json()["items"] == []
    assert request(setup, "GET", original).json()["refundable_remaining"] == "0.0000"
    code(link(setup, replacement, original, "0.0001"), 409, "transaction_voided")
    for row in request(setup, "GET", original, "?active=false").json()["items"]:
        assert not row["active"]
        assert request(setup, "DELETE", original, "/" + row["id"]).status_code == 204


@pytest.mark.parametrize("member", [False, True])
def test_roles_tenant_scope_and_same_token_revocation(
    relations: UploadSetup, member: bool
) -> None:
    from sqlalchemy import insert, select, update

    from app.models import AuditEvent, LedgerMembership

    setup = relations
    source, target = tx(setup, "10", "inflow"), tx(setup)
    foreign = tx(setup, actor=setup.other)
    actor = setup.other if member else setup.access
    if member:
        with setup.engine.begin() as conn:
            conn.execute(
                insert(LedgerMembership).values(
                    ledger_id=setup.access.ledger_id,
                    user_id=actor.user_id,
                    role="editor",
                )
            )
    else:
        for method in ("GET", "POST", "DELETE"):
            response = request(
                setup,
                method,
                source,
                "/" + str(uuid4()) if method == "DELETE" else "",
                actor=setup.other,
            )
            code(response, 404, "not_found")
    code(link(setup, source, foreign), 404, "not_found")
    code(request(setup, "GET", foreign), 404, "not_found")
    code(link(setup, foreign, target), 404, "not_found")
    saved = link(setup, source, target, actor=actor)
    assert saved.status_code == 201
    relation_id = saved.json()["id"]
    if not member:
        code(
            request(setup, "DELETE", source, "/" + relation_id, actor=setup.other),
            404,
            "not_found",
        )
    code(request(setup, "DELETE", foreign, "/" + relation_id), 404, "not_found")
    with setup.engine.connect() as conn:
        rows = (
            conn.execute(
                select(AuditEvent).where(
                    AuditEvent.event_type == "transaction.relation_created"
                )
            )
            .mappings()
            .all()
        )
        assert (
            len(rows) == 1
            and rows[0]["user_id"] == actor.user_id
            and rows[0]["metadata_json"] is None
        )
    assert request(setup, "GET", target, actor=actor).status_code == 200
    assert (
        request(setup, "DELETE", target, "/" + relation_id, actor=actor).status_code
        == 204
    )
    code(
        request(setup, "DELETE", target, "/" + relation_id, actor=actor),
        404,
        "not_found",
    )
    relation_id = link(setup, source, target, actor=actor).json()["id"]
    with setup.engine.begin() as conn:
        conn.execute(
            update(LedgerMembership)
            .where(
                LedgerMembership.ledger_id == setup.access.ledger_id,
                LedgerMembership.user_id == actor.user_id,
            )
            .values(role="viewer")
        )
    assert request(setup, "GET", target, actor=actor).status_code == 200
    code(link(setup, source, target, actor=actor), 403, "insufficient_ledger_role")
    code(
        request(setup, "DELETE", source, "/" + relation_id, actor=actor),
        403,
        "insufficient_ledger_role",
    )
    with setup.engine.begin() as conn:
        conn.execute(
            delete(LedgerMembership).where(
                LedgerMembership.ledger_id == setup.access.ledger_id,
                LedgerMembership.user_id == actor.user_id,
            )
        )
    for method in ("GET", "POST", "DELETE"):
        code(
            request(
                setup,
                method,
                source,
                "/" + relation_id if method == "DELETE" else "",
                actor=actor,
            ),
            404,
            "not_found",
        )


@pytest.mark.parametrize("method", ["POST", "DELETE"])
def test_audit_failure_is_atomic(relations: UploadSetup, method: str) -> None:
    from sqlalchemy import event, select

    from app.models import AuditEvent, CorrectionEvent

    setup = relations
    source, target = tx(setup, "10", "inflow"), tx(setup)
    suffix = ""
    if method == "DELETE":
        suffix = "/" + link(setup, source, target).json()["id"]
    with setup.engine.connect() as conn:
        before = [
            conn.execute(select(model)).all()
            for model in (TransactionRelation, AuditEvent, CorrectionEvent)
        ]

    def fail(*args: Any) -> None:
        if args[2].startswith("INSERT INTO audit_events"):
            raise RuntimeError("synthetic-private-audit-failure")

    engine = setup.app.state.provisioning_engine
    event.listen(engine, "before_cursor_execute", fail)
    try:
        response = (
            link(setup, source, target)
            if method == "POST"
            else request(setup, method, source, suffix)
        )
    finally:
        event.remove(engine, "before_cursor_execute", fail)
    code(response, 500, "internal_error")
    assert "synthetic-private" not in response.text
    with setup.engine.connect() as conn:
        assert [
            conn.execute(select(model)).all()
            for model in (TransactionRelation, AuditEvent, CorrectionEvent)
        ] == before


@pytest.mark.parametrize(
    "kind", ["refund_of", "reversal_of", "duplicate_of", "related_to"]
)
def test_financial_edit_guard(relations: UploadSetup, kind: str) -> None:
    setup = relations
    source = tx(setup, "15", "outflow" if kind == "duplicate_of" else "inflow")
    target = tx(setup)
    saved = link(setup, source, target, None if kind == "duplicate_of" else "15", kind)
    assert saved.status_code == 201
    detail = transaction_request(setup, "GET", target).json()
    assert (
        transaction_request(
            setup, "PATCH", target, json={"notes": "changed"}
        ).status_code
        == 200
    )
    assert (
        transaction_request(
            setup, "PATCH", target, json={"amount": "15.0000"}
        ).status_code
        == 200
    )
    for key in (source, target):
        current = transaction_request(setup, "GET", key).json()
        for change in (
            {
                "amount": "14",
                "allocations": [{**current["allocations"][0], "amount": "14"}],
            },
            {"currency": "EUR", "allocations": current["allocations"]},
            {
                "direction": "inflow"
                if current["direction"] == "outflow"
                else "outflow",
                "allocations": current["allocations"],
            },
        ):
            if kind in {"refund_of", "reversal_of"} or (
                kind == "duplicate_of" and "direction" in change
            ):
                code(
                    transaction_request(setup, "PATCH", key, json=change),
                    409,
                    "transaction_relations_conflict",
                )
    assert request(setup, "DELETE", source, "/" + saved.json()["id"]).status_code == 204
    assert (
        transaction_request(
            setup,
            "PATCH",
            target,
            json={"currency": "EUR", "allocations": detail["allocations"]},
        ).status_code
        == 200
    )


def test_foreign_relation_id_cannot_be_deleted_through_own_parent(
    relations: UploadSetup,
) -> None:
    from sqlalchemy import select

    from app.models import AuditEvent

    setup = relations
    own, foreign = tx(setup), tx(setup, actor=setup.other)
    refund = tx(setup, "10", "inflow", actor=setup.other)
    saved = link(
        setup, refund, foreign, actor=setup.other, ledger=setup.other.ledger_id
    )
    assert saved.status_code == 201
    with setup.engine.connect() as conn:
        before = [
            conn.execute(select(model)).all()
            for model in (TransactionRelation, AuditEvent)
        ]
    missing = request(setup, "DELETE", own, "/" + str(uuid4()))
    denied = request(setup, "DELETE", own, "/" + saved.json()["id"])
    code(denied, 404, "not_found")
    assert denied.json() == missing.json()
    assert request(setup, "GET", own).json()["items"] == []
    with setup.engine.connect() as conn:
        assert [
            conn.execute(select(model)).all()
            for model in (TransactionRelation, AuditEvent)
        ] == before


@pytest.mark.parametrize("kind", ["duplicate_of", "related_to"])
def test_unconstrained_edits_remain_available(
    relations: UploadSetup, kind: str
) -> None:
    setup = relations
    source, target = tx(setup), tx(setup)
    assert link(setup, source, target, None, kind).status_code == 201
    current = transaction_request(setup, "GET", target).json()
    changes = {
        "amount": "14",
        "currency": "EUR",
        "allocations": [{**current["allocations"][0], "amount": "14"}],
    }
    if kind == "related_to":
        changes["direction"] = "inflow"
    assert transaction_request(setup, "PATCH", target, json=changes).status_code == 200


@pytest.mark.parametrize(
    "query",
    [
        "limit=0",
        "limit=101",
        "limit=1&limit=2",
        "active=yes",
        "cursor=bad",
        "unknown=x",
    ],
)
def test_query_validation(relations: UploadSetup, query: str) -> None:
    code(request(relations, "GET", tx(relations), "?" + query), 422, "validation_error")


def test_posted_authority_is_rejected_after_auth(relations: UploadSetup) -> None:
    setup = relations
    source, target = tx(setup, "10", "inflow"), tx(setup)
    for field, value in (
        ("ledger_id", str(setup.other.ledger_id)),
        ("user_confirmed", False),
        ("confidence", "1"),
    ):
        code(
            request(
                setup,
                "POST",
                source,
                json={
                    "to_transaction_id": target,
                    "relation_type": "refund_of",
                    "amount": "10",
                    field: value,
                },
            ),
            422,
            "validation_error",
        )
    response = setup.client.post(
        f"/api/v1/ledgers/{setup.access.ledger_id}/transactions/bad/relations",
        content="invalid",
    )
    assert response.status_code == 401


def test_relation_queries_are_scoped_and_reads_are_bounded(
    relations: UploadSetup,
) -> None:
    from sqlalchemy import event

    setup = relations
    source, target = tx(setup, "10", "inflow"), tx(setup)
    observations: list[bool] = []
    selects: list[int] = []

    def observe(_conn: Any, _cursor: Any, sql: str, *_args: Any) -> None:
        if "transaction_relations" in sql:
            if sql.startswith(("SELECT", "DELETE")):
                observations.append(
                    "transaction_relations.ledger_id =" in sql.split("WHERE", 1)[-1]
                )
            if sql.startswith("INSERT"):
                observations.append("ledger_id" in sql.split("VALUES", 1)[0])
        if sql.startswith("SELECT"):
            selects.append(1)

    engine = setup.app.state.provisioning_engine
    event.listen(engine, "before_cursor_execute", observe)
    try:
        saved = link(setup, source, target)
        assert saved.status_code == 201
        for i in range(3):
            another = tx(setup, "1", "inflow")
            assert link(setup, another, target, "1").status_code == 201
        selects.clear()
        page = request(setup, "GET", target, "?limit=1").json()
        one_count = len(selects)
        selects.clear()
        assert len(request(setup, "GET", target, "?limit=100").json()["items"]) == 4
        assert len(selects) == one_count
        assert page["refunded_total"] == "13.0000"
        assert (
            request(setup, "DELETE", source, "/" + saved.json()["id"]).status_code
            == 204
        )
        assert observations and all(observations)
    finally:
        event.remove(engine, "before_cursor_execute", observe)

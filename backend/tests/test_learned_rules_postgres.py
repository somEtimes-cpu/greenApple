"""PEI-065 real HTTP/JWT reads and byte-identical historical delete safety."""

import json
from datetime import UTC, datetime, tzinfo
from typing import Any, Self
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event, insert, select, update
from sqlalchemy.orm import Session
from test_category_preferences_postgres import preference
from test_category_preferences_postgres import request as preference_request
from test_evidence_upload_http_postgres import UploadSetup, upload_setup
from test_merchant_stats_postgres import category, create, merchant

from app.auth.ledger import LedgerAccess
from app.merchants import management
from app.merchants.items import exact_item_mappings, learn_confirmed_items
from app.merchants.management import delete_mapping
from app.models import (
    AuditEvent,
    CorrectionEvent,
    Ledger,
    LedgerMembership,
    MerchantItemMapping,
    Transaction,
    TransactionAllocation,
    TransactionItem,
)

__all__ = ["upload_setup"]


def request(
    setup: UploadSetup,
    path: str,
    *,
    method: str = "GET",
    actor: LedgerAccess | None = None,
    ledger: UUID | None = None,
    **kwargs: Any,
) -> Any:
    return setup.client.request(
        method,
        f"/api/v1/ledgers/{ledger or setup.access.ledger_id}/{path}",
        headers={
            "Authorization": "Bearer "
            + setup.token_for(subject=str((actor or setup.access).user_id))
        },
        **kwargs,
    )


def seed(
    setup: UploadSetup,
    *,
    access: LedgerAccess | None = None,
    name: str = "Same merchant",
) -> tuple[UUID, UUID]:
    access = access or setup.access
    cat = category(setup, access=access)
    key = merchant(setup, create(setup, cat, access=access, merchant_display_name=name))
    with setup.engine.begin() as conn:
        learn_confirmed_items(
            connection=conn,
            access=access,
            merchant_id=key,
            observations=[("Face cream", cat), ("Face cream", cat)],
        )
        mapping = conn.scalar(
            select(MerchantItemMapping.id).where(MerchantItemMapping.merchant_id == key)
        )
        assert mapping is not None
    return key, mapping


@pytest.mark.parametrize("role", ["owner", "editor", "viewer", None])
def test_new_routes_membership_and_delete_roles(
    upload_setup: UploadSetup, role: str | None
) -> None:
    setup = upload_setup
    key, mapping = seed(setup)
    actor = setup.access if role == "owner" else setup.other
    if role in {"editor", "viewer"}:
        with setup.engine.begin() as conn:
            conn.execute(
                insert(LedgerMembership).values(
                    ledger_id=setup.access.ledger_id, user_id=actor.user_id, role=role
                )
            )
    for path in [
        "merchants",
        "merchant-item-mappings",
        f"merchants/{key}/category-profile",
    ]:
        result = request(setup, path, actor=actor)
        assert result.status_code == (404 if role is None else 200), result.text
        assert result.headers["Cache-Control"] == "no-store"
    result = request(
        setup, f"merchant-item-mappings/{mapping}", method="DELETE", actor=actor
    )
    assert result.status_code == (
        404 if role is None else 403 if role == "viewer" else 204
    )


def test_foreign_ids_and_no_existence_leaks(upload_setup: UploadSetup) -> None:
    setup = upload_setup
    key, mapping = seed(setup, access=setup.other)
    for target in (key, uuid4()):
        assert request(setup, f"merchants/{target}/category-profile").status_code == 404
        assert (
            request(
                setup, "merchant-item-mappings", params={"merchant_id": str(target)}
            ).status_code
            == 404
        )
    for target in (mapping, uuid4()):
        assert (
            request(
                setup, f"merchant-item-mappings/{target}", method="DELETE"
            ).status_code
            == 404
        )
    assert request(setup, "merchants").json()["items"] == []
    assert request(setup, "merchant-item-mappings").json()["items"] == []
    # Membership wins over invalid private query/body parsing.
    assert (
        request(
            setup, "merchant-item-mappings?cursor=bad", ledger=setup.other.ledger_id
        ).status_code
        == 404
    )
    assert (
        request(
            setup,
            f"merchant-item-mappings/{mapping}",
            method="DELETE",
            ledger=setup.other.ledger_id,
            content=b"bad",
        ).status_code
        == 404
    )


def test_pages_search_filter_and_mapping_fields(upload_setup: UploadSetup) -> None:
    setup = upload_setup
    first, mapping = seed(setup, name="Store 100%_Good")
    second, _ = seed(setup, name="Store 100xxGood")
    for path in ("merchants", "merchant-item-mappings"):
        page = request(setup, path, params={"limit": 1}).json()
        following = request(
            setup, path, params={"limit": 1, "cursor": page["next_cursor"]}
        ).json()
        assert len(page["items"]) == len(following["items"]) == 1
        assert page["items"][0]["id"] != following["items"][0]["id"]
        assert following["next_cursor"] is None
    matched = request(setup, "merchants", params={"query": "%_gOoD"}).json()["items"]
    assert [row["id"] for row in matched] == [str(first)]
    assert matched[0]["transaction_count"] == 1
    filtered = request(
        setup, "merchant-item-mappings", params={"merchant_id": str(first)}
    ).json()["items"]
    assert len(filtered) == 1 and filtered[0]["id"] == str(mapping)
    assert filtered[0]["merchant_id"] != str(second)
    assert filtered[0]["descriptor_example"] == "Face cream"
    assert filtered[0]["merchant_name"] == "Store 100%_Good"
    assert (
        filtered[0]["observation_count"] == 2 and filtered[0]["correction_count"] == 0
    )
    assert filtered[0]["confidence"] == "0.6667" and filtered[0]["category_name"]
    assert filtered[0]["last_seen_at"]


@pytest.mark.parametrize("path", ["merchants", "merchant-item-mappings"])
@pytest.mark.parametrize(
    "query", ["limit=0", "limit=101", "cursor=bad", "limit=1&limit=2", "surprise=1"]
)
def test_query_validation(upload_setup: UploadSetup, path: str, query: str) -> None:
    assert request(upload_setup, f"{path}?{query}").status_code == 422


def test_profile_uses_today_in_ledger_timezone_and_decimal_shares(
    upload_setup: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = upload_setup
    key, _ = seed(setup)
    with setup.engine.begin() as conn:
        conn.execute(
            update(Ledger)
            .where(Ledger.id == setup.access.ledger_id)
            .values(timezone="America/Chicago")
        )

    class Clock(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> Self:
            return cls(2026, 11, 2, 5, 59, tzinfo=UTC)

    monkeypatch.setattr(management, "datetime", Clock)
    result = request(setup, f"merchants/{key}/category-profile")
    assert result.status_code == 200
    body = result.json()
    assert body["as_of"] == "2026-11-01" and body["merchant_name"] == "Same merchant"
    assert body["categories"][0]["share"] == "1.00000000"
    assert body["categories"][0]["transaction_count"] == 1
    assert body["categories"][0]["category_name"]


def history_bytes(setup: UploadSetup) -> bytes:
    with setup.engine.connect() as conn:
        snapshot = {
            model.__tablename__: [
                dict(row)
                for row in conn.execute(
                    select(model)
                    .where(model.ledger_id == setup.access.ledger_id)
                    .order_by(model.id)
                ).mappings()
            ]
            for model in (
                Transaction,
                TransactionItem,
                TransactionAllocation,
                CorrectionEvent,
            )
        }
    assert all(snapshot.values())
    return json.dumps(
        snapshot, default=str, sort_keys=True, separators=(",", ":")
    ).encode()


@pytest.mark.parametrize("kind", ["mapping", "preference"])
def test_delete_preserves_history_byte_for_byte(
    upload_setup: UploadSetup, kind: str
) -> None:
    setup = upload_setup
    key, mapping = seed(setup)
    with setup.engine.begin() as conn:
        transaction = conn.execute(
            select(Transaction.id).where(Transaction.merchant_id == key)
        ).scalar_one()
        cat = conn.execute(
            select(MerchantItemMapping.preferred_category_id).where(
                MerchantItemMapping.id == mapping
            )
        ).scalar_one()
        assert cat is not None
        item = uuid4()
        conn.execute(
            insert(TransactionItem).values(
                id=item,
                ledger_id=setup.access.ledger_id,
                transaction_id=transaction,
                item_order=0,
                raw_description="Face cream",
                category_id=cat,
                user_confirmed=True,
            )
        )
        conn.execute(
            insert(CorrectionEvent).values(
                id=uuid4(),
                ledger_id=setup.access.ledger_id,
                user_id=setup.access.user_id,
                entity_type="transaction_item",
                entity_id=item,
                field_name="category_id",
                previous_value=None,
                corrected_value=str(cat),
                context_json={"reason": "synthetic confirmation"},
            )
        )
    rule = preference(setup, cat)
    before = history_bytes(setup)
    if kind == "mapping":
        response = request(setup, f"merchant-item-mappings/{mapping}", method="DELETE")
        resource_id = mapping
    else:
        response = preference_request(setup, "DELETE", rule["id"])
        resource_id = UUID(rule["id"])
    assert response.status_code == 204
    assert history_bytes(setup) == before
    with setup.engine.connect() as conn:
        audit = (
            conn.execute(
                select(AuditEvent).where(
                    AuditEvent.resource_id == resource_id,
                    AuditEvent.event_type.like("%.deleted"),
                )
            )
            .mappings()
            .one()
        )
        assert (
            audit["metadata_json"] is None
            and audit["ledger_id"] == setup.access.ledger_id
        )
        if kind == "mapping":
            assert (
                exact_item_mappings(
                    connection=conn,
                    access=setup.access,
                    merchant_name="Same merchant",
                    descriptions=["Face cream"],
                )
                == []
            )


def test_audit_failure_rolls_back_delete(upload_setup: UploadSetup) -> None:
    setup = upload_setup
    _, mapping = seed(setup)

    def fail_audit(
        conn: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        many: bool,
    ) -> None:
        if statement.startswith("INSERT INTO audit_events"):
            raise RuntimeError("synthetic audit failure")

    event.listen(setup.engine, "before_cursor_execute", fail_audit)
    try:
        with (
            Session(setup.engine) as session,
            pytest.raises(RuntimeError, match="synthetic"),
        ):
            delete_mapping(session=session, access=setup.access, mapping_id=mapping)
    finally:
        event.remove(setup.engine, "before_cursor_execute", fail_audit)
    assert request(setup, "merchant-item-mappings").json()["items"][0]["id"] == str(
        mapping
    )
